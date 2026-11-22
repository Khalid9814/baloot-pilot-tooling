import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import hashlib
import json
import os
import tempfile
import unittest
from unittest import mock

import claim_snapshot as leases
import decision_inventory
from pr_lifecycle import claim_mutex


class ClaimSnapshotRevision(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.pr='12';self.claim=self.state/f'claimlock-{self.pr}';self.claim.mkdir()
        decision_inventory.publish_current(self.state)
        self.generation='a'*32
        (self.claim/'holder').write_text('khalidWorks 42\n')
        (self.claim/'generation').write_text(self.generation+'\n')
        (self.claim/'identity.json').write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5,observed=100.5)))
        self.holder=dict(host='khalidWorks',pid=42,boot_id='boot-x',start_time=100.5,claim_generation=self.generation)
        self.now=1_000_000_000_000
        clock=mock.patch.object(leases,'_now_ns',lambda:self.now);clock.start();self.addCleanup(clock.stop)

    def locked(self,fn,*args):
        with claim_mutex(self.state):return fn(self.state,self.pr,*args)

    def acquire(self):return self.locked(leases.acquire_locked,self.holder)

    def validate(self,holder,token):return self.locked(leases.validate_locked,holder,token)

    def publish_inventory(self):decision_inventory.publish_current(self.state)

    def test_public_acquire_validate_wrappers_use_bounded_mutex(self):
        with mock.patch.object(leases,'claim_mutex',wraps=claim_mutex) as mutex:
            first=leases.acquire(self.state,self.pr,self.holder)
            checked=leases.validate(self.state,self.pr,self.holder,first['token'])
        self.assertEqual(first['revision'],checked['revision'])
        self.assertEqual(mutex.call_count,2)

    def test_wrong_holder_comparisons_leave_record_unchanged(self):
        row=self.acquire();path=self.state/f'.claim-lease-{self.pr}.json';before=path.read_bytes()
        for field,value in [('host','sknana'),('pid',43),('boot_id','other'),('start_time',101.0),
                            ('claim_generation','b'*32),('token','bad')]:
            with self.subTest(field=field):
                holder=dict(self.holder);token=row['token']
                if field=='token':token=value
                else:holder[field]=value
                with self.assertRaisesRegex(ValueError,'^wrong holder$'):self.validate(holder,token)
                self.assertEqual(path.read_bytes(),before)

    def test_expiry_strict_boundary_and_reacquire_counter(self):
        row=self.acquire();self.now=row['expires_at_ns']-1
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])
        self.now=row['expires_at_ns']
        with self.assertRaisesRegex(ValueError,'^lease expired$'):self.validate(self.holder,row['token'])

    def test_validate_clock_rollback_refuses(self):
        row=self.acquire();self.validate(self.holder,row['token']);self.now-=1
        with self.assertRaisesRegex(ValueError,'^lease clock rolled back$'):
            self.validate(self.holder,row['token'])

    def test_counter_increases_after_expiry(self):
        row=self.acquire();self.now=row['expires_at_ns']
        fresh=self.acquire();self.assertGreater(fresh['revision'],row['revision'])

    def test_digest_required(self):
        row=self.acquire();path=self.state/'required-12.txt';path.write_bytes(b'file.py\ttext\n')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_digest_owner_scope(self):
        row=self.acquire();path=self.state/'owner-scope-12';path.write_bytes(b'{"operation":"scope"}')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_digest_amendment(self):
        row=self.acquire();(self.state/'packet-amendment-12.json').write_text('{"version":1}')
        self.publish_inventory()
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_deeply_nested_json_refuses_at_each_input_site(self):
        nested='['*20000+']'*20000
        (self.state/'packet-amendment-12.json').write_text(nested)
        self.publish_inventory()
        with self.subTest(site='packet-amendment'),self.assertRaisesRegex(ValueError,'^lease input invalid$'):
            self.acquire()
        (self.state/'packet-amendment-12.json').unlink()
        self.publish_inventory()
        (self.claim/'identity.json').write_text(nested)
        with self.subTest(site='identity.json'),self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):
            self.acquire()
        (self.claim/'identity.json').write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5,observed=100.5)))
        (self.state/f'.claim-lease-{self.pr}.json').write_text(nested)
        with self.subTest(site='claim lease'),self.assertRaisesRegex(ValueError,'^lease corrupt$'):
            self.acquire()

    def test_deep_inventory_json_refuses_through_capture(self):
        (self.state/'decision-inventory.json').write_text('['*20000+']'*20000)
        with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):
            self.locked(leases._capture)

    def test_unbound_incident_marker_is_skipped(self):
        row=self.acquire();marker=self.state/'ESCALATE-task-task-incident-unbound'
        marker.write_text('incident pr=\n');(self.state/'task-incident-unbound').mkdir()
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])

    def test_digest_incident(self):
        row=self.acquire();marker=self.state/'ESCALATE-task-task-incident-x';root=self.state/'task-incident-x'
        root.mkdir();(root/'history.bundle').write_bytes(b'one');marker.write_text('incident pr=12\n')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_digest_recovery_tree(self):
        marker=self.state/'ESCALATE-task-task-incident-x';root=self.state/'task-incident-x'
        root.mkdir();(root/'history.bundle').write_bytes(b'one');marker.write_text('incident pr=12\n')
        row=self.acquire();(root/'history.bundle').write_bytes(b'two')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_incident_exact_pr_match_avoids_1_12_collision(self):
        self.pr='1';self.holder['claim_generation']=self.generation
        one=self.state/'claimlock-1';one.mkdir()
        for name,raw in [('holder',b'khalidWorks 42\n'),('generation',(self.generation+'\n').encode()),
                         ('identity.json',json.dumps(dict(pid=42,boot='boot-x',created=100.5)).encode())]:(one/name).write_bytes(raw)
        row=self.acquire();m=self.state/'ESCALATE-task-task-incident-collision';m.write_text('incident pr=12\n')
        (self.state/'task-incident-collision').mkdir()
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])

    def test_symlink_and_malformed_digest_inputs_refuse(self):
        row=self.acquire();decision=self.state/'fix-round-limit';decision.symlink_to(self.state/'.claimlock.mutex')
        with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.validate(self.holder,row['token'])
        decision.unlink()
        for name in ('required-12.txt','owner-scope-12'):
            with self.subTest(name=name):
                link=self.state/name;link.symlink_to(self.state/'missing')
                with self.assertRaisesRegex(ValueError,'^lease input invalid$'):self.validate(self.holder,row['token'])
                link.unlink()
        (self.state/'owner-scope-12').write_text('bad\xff',encoding='latin1')
        with self.assertRaisesRegex(ValueError,'^lease input invalid$'):self.validate(self.holder,row['token'])
        (self.state/'owner-scope-12').write_text('{broken')
        with self.assertRaisesRegex(ValueError,'^lease input invalid$'):self.validate(self.holder,row['token'])

    def test_recovery_caps_and_bad_tree_fail_closed(self):
        marker=self.state/'ESCALATE-task-task-incident-cap';marker.write_text('incident pr=12')
        root=self.state/'task-incident-cap';root.mkdir();file=root/'history.bundle';file.write_bytes(b'12345')
        with mock.patch.object(leases,'LEASE_FILE_MAX',4),self.assertRaisesRegex(ValueError,'^lease recovery file too large$'):
            self.acquire()
        with mock.patch.object(leases,'LEASE_FILE_MAX',10),mock.patch.object(leases,'LEASE_TREE_MAX',4),\
             self.assertRaisesRegex(ValueError,'^lease recovery tree too large$'):self.acquire()
        file.unlink();(root/'link').symlink_to(self.state/'missing')
        with self.assertRaisesRegex(ValueError,'^lease input invalid$'):self.acquire()

    def test_recovery_walk_errors_fail_closed(self):
        row=self.acquire();marker=self.state/'ESCALATE-task-task-incident-unreadable';marker.write_text('incident pr=12')
        (self.state/'task-incident-unreadable').mkdir()
        original_walk=os.walk;root=self.state/'task-incident-unreadable'
        def failed_walk(*args,**kwargs):
            if Path(args[0])==root:
                if kwargs.get('onerror'):kwargs['onerror'](PermissionError('unreadable'))
                return iter(())
            return original_walk(*args,**kwargs)
        with mock.patch.object(leases.os,'walk',failed_walk),self.assertRaisesRegex(ValueError,'^lease input unreadable$'):
            self.validate(self.holder,row['token'])

    def test_inventory_failure_fails_closed(self):
        with mock.patch('decision_inventory.read_view',side_effect=OSError('inventory unavailable')):
            with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()

    def test_inventory_manifest_missing_fails_closed(self):
        (self.state/'decision-inventory.json').unlink()
        with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()

    def test_inventory_disk_mismatch_fails_closed(self):
        (self.state/'fix-round-limit').write_text('7\n')
        with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()

    def test_generation_supersedes(self):
        row=self.acquire();self.generation='c'*32;(self.claim/'generation').write_text(self.generation+'\n')
        with self.assertRaisesRegex(ValueError,'^lease superseded$'):self.validate(self.holder,row['token'])

    def test_new_generation_acquire_supersedes_old_lease_immediately(self):
        old_holder=dict(self.holder);old=self.acquire();self.generation='b'*32
        (self.claim/'generation').write_text(self.generation+'\n')
        (self.claim/'holder').write_text('khalidWorks 43\n')
        (self.claim/'identity.json').write_text(json.dumps(dict(pid=43,boot='boot-x',created=101.5,observed=101.5)))
        new_holder=dict(host='khalidWorks',pid=43,boot_id='boot-x',start_time=101.5,claim_generation=self.generation)
        self.holder=new_holder
        fresh=self.acquire()
        self.assertEqual(fresh['revision'],old['revision']+1)
        self.assertNotEqual(fresh['token'],old['token'])
        stored=leases._load_lease(self.state,self.pr)['superseded_lease']
        self.assertEqual(stored,dict(holder=old_holder,token_sha256=hashlib.sha256(old['token'].encode()).hexdigest()))
        with self.assertRaisesRegex(ValueError,'^lease superseded$'):
            self.validate(old_holder,old['token'])

    def test_active_acquire_refuses_and_expiry_allows_new_lease(self):
        row=self.acquire()
        with self.assertRaisesRegex(ValueError,'^lease already held$'):self.acquire()
        self.now=row['expires_at_ns'];fresh=self.acquire();self.assertGreater(fresh['revision'],row['revision'])

    def test_identity_failure_mappings(self):
        row=self.acquire()
        with mock.patch('repair_lifecycle.records.lease_identity',side_effect=ValueError('claim generation read')):
            with self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])
        from repair_lifecycle.records import read as record_read
        def failed_generation_read(path,*args,**kwargs):
            if Path(path).name=='generation':raise OSError('generation read')
            return record_read(path,*args,**kwargs)
        with mock.patch('repair_lifecycle.records.read',failed_generation_read):
            with self.assertRaisesRegex(ValueError,'^wrong holder$'):self.validate(self.holder,row['token'])
        from repair_lifecycle.records import read as bounded_read
        def failed_identity_read(path,*args,**kwargs):
            if path.name=='identity.json':raise OSError('identity read')
            return bounded_read(path,*args,**kwargs)
        with mock.patch('repair_lifecycle.records.read',failed_identity_read):
            with self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])

    def test_identity_fifo_and_oversized_refuse(self):
        row=self.acquire()
        identity=self.claim/'identity.json'
        valid=json.dumps(dict(pid=42,boot='boot-x',created=100.5)).encode()
        identity.write_bytes(valid+b' '*(4097-len(valid)))
        with self.subTest(input='oversized'),self.assertRaisesRegex(
                ValueError,'^claim process identity is unavailable$'):
            self.validate(self.holder,row['token'])
        identity.unlink()
        os.mkfifo(identity)
        try:
            with self.subTest(input='FIFO'),self.assertRaisesRegex(
                    ValueError,'^claim process identity is unavailable$'):
                self.validate(self.holder,row['token'])
        finally:
            identity.unlink(missing_ok=True)

    def test_claimlock_metadata_fifo_and_oversized_refuse_at_each_site(self):
        sites=('holder-generation','holder','identity-match-generation','locked-generation')
        for site in sites:
            for kind in ('fifo','oversized'):
                with self.subTest(site=site,kind=kind):
                    (self.claim/'generation').write_text(self.generation+'\n')
                    (self.claim/'holder').write_text('khalidWorks 42\n')
                    (self.claim/'identity.json').write_text(json.dumps(
                        dict(pid=42,boot='boot-x',created=100.5,observed=100.5)))
                    (self.state/f'.claim-lease-{self.pr}.json').unlink(missing_ok=True)
                    path=self.claim/('generation' if site.endswith('generation') else 'holder')
                    if kind=='fifo':path.unlink();os.mkfifo(path)
                    else:path.write_bytes(b'x'*((128 if path.name=='generation' else 512)+1))
                    try:
                        if site.startswith('holder-'):
                            call=lambda:leases._holder(self.state,self.pr,self.holder)
                        else:
                            path.unlink(missing_ok=True)
                            (self.claim/'generation').write_text(self.generation+'\n')
                            (self.claim/'holder').write_text('khalidWorks 42\n')
                            row=self.acquire()
                            path=self.claim/'generation'
                            if kind=='fifo':path.unlink();os.mkfifo(path)
                            else:path.write_bytes(b'x'*129)
                            call=(lambda:self.acquire()) if site=='locked-generation' else (
                                lambda:self.validate(self.holder,row['token']))
                        with self.assertRaises(ValueError):call()
                    finally:
                        path.unlink(missing_ok=True)

    def test_MUTATION_IDENTITY_UNBOUNDED_READ(self):
        row=self.acquire();original=Path.read_bytes;seen=[]
        def observe(path,*args,**kwargs):
            if path.name=='identity.json':seen.append(path)
            return original(path,*args,**kwargs)
        with mock.patch.object(Path,'read_bytes',observe):
            self.validate(self.holder,row['token'])
        self.assertEqual(seen,[])

    def test_replace_failure_preserves_old_lease_and_corrupt_files_remain(self):
        row=self.acquire();path=self.state/f'.claim-lease-{self.pr}.json';before=path.read_bytes()
        with mock.patch.object(leases.os,'replace',side_effect=OSError('injected')):
            with self.assertRaises(OSError):self.locked(leases.validate_locked,self.holder,row['token'])
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])
        for raw in (b'{',b'{"version":1}'):
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
            self.assertEqual(path.read_bytes(),raw)

    def test_symlink_lease_path_refuses_without_overwrite(self):
        row=self.acquire();path=self.state/f'.claim-lease-{self.pr}.json';target=self.state/'target'
        target.write_bytes(path.read_bytes());path.unlink();path.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
        self.assertTrue(path.is_symlink())



if __name__=='__main__':unittest.main()
