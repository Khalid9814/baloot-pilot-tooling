import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hashlib, json, os
import unittest
from unittest import mock
import claim_snapshot as leases
from pr_lifecycle import claim_mutex
from sup.tests.support.claim_snapshot_fixture import ClaimSnapshotFixture
class ClaimSnapshotRevision(ClaimSnapshotFixture, unittest.TestCase):
    def test_renew_caps_expiry_and_refuses_at_maximum(self):
        row=self.acquire()
        issued=leases._load_lease(self.state,self.pr)['issued_at_ns']
        for seconds in range(100,801,100):
            self.now=issued+seconds*1_000_000_000
            renewed=self.locked(leases.renew_locked,self.holder,row['token'])
        self.assertEqual(renewed['expires_at_ns'],issued+leases.LEASE_MAX_NS)
        self.now=renewed['expires_at_ns']
        with self.assertRaisesRegex(ValueError,'^lease expired$'):
            self.locked(leases.renew_locked,self.holder,row['token'])

    def test_renew_refuses_expired_and_changed_digest(self):
        row=self.acquire();self.now=row['expires_at_ns']
        with self.assertRaisesRegex(ValueError,'^lease expired$'):
            self.locked(leases.renew_locked,self.holder,row['token'])
        self.now=leases._load_lease(self.state,self.pr)['issued_at_ns']+1
        (self.state/'required-12.txt').write_text('file.py\ttext\n')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):
            self.locked(leases.renew_locked,self.holder,row['token'])

    def test_release_preserves_revision_for_reacquire(self):
        row=self.acquire()
        released=self.locked(leases.release_locked,self.holder,row['token'])
        self.assertEqual(released,dict(ok=True,revision=row['revision'],released=True))
        fresh=self.acquire()
        self.assertEqual(fresh['revision'],row['revision']+1)
        self.assertNotEqual(fresh['token'],row['token'])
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
                if field!='token':
                    with self.assertRaisesRegex(ValueError,'^wrong holder$'):self.locked(leases.acquire_locked,holder)
                self.assertEqual(path.read_bytes(),before)
    def test_time_boundaries_and_active_lease(self):
        row=self.acquire();self.now=row['expires_at_ns']-1
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])
        self.now=row['expires_at_ns']
        with self.assertRaisesRegex(ValueError,'^lease expired$'):self.validate(self.holder,row['token'])
        row=self.acquire();self.validate(self.holder,row['token']);self.now-=1
        with self.assertRaisesRegex(ValueError,'^lease clock rolled back$'):self.validate(self.holder,row['token'])
        self.now=row['expires_at_ns']
        row=self.acquire()
        with self.assertRaisesRegex(ValueError,'^lease already held$'):self.acquire()
        self.now=row['expires_at_ns'];fresh=self.acquire();self.assertGreater(fresh['revision'],row['revision'])
    def test_digest_inputs(self):
        for name,raw in (('required-12.txt',b'file.py\ttext\n'),
                         ('owner-scope-12',b'{"operation":"scope"}'),
                         ('packet-amendment-12.json',b'{"version":1}')):
            with self.subTest(name=name):
                (self.state/f'.claim-lease-{self.pr}.json').unlink(missing_ok=True)
                row=self.acquire();(self.state/name).write_bytes(raw)
                if name.startswith('packet-amendment-'):self.publish_inventory()
                with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):
                    self.validate(self.holder,row['token'])
    def test_deeply_nested_json_refuses_at_each_input_site(self):
        nested='['*20000+']'*20000
        (self.state/'packet-amendment-12.json').write_text(nested);self.publish_inventory()
        with self.subTest(site='packet-amendment'),self.assertRaisesRegex(ValueError,'^lease input invalid$'):self.acquire()
        (self.state/'packet-amendment-12.json').unlink();self.publish_inventory()
        (self.claim/'identity.json').write_text(nested)
        with self.subTest(site='identity.json'),self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.acquire()
        (self.claim/'identity.json').write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5,observed=100.5)));(self.state/f'.claim-lease-{self.pr}.json').write_text(nested)
        with self.subTest(site='claim lease'),self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
        (self.state/'decision-inventory.json').write_text(nested)
        with self.subTest(site='decision inventory'),self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.locked(leases._capture)
    def test_incident_marker_filter_and_malformed_refusal(self):
        for suffix,raw,error in (('unbound',b'incident pr=\n',None),('handled',b'incident pr=12\n',None),('unhandled',b'incident pr=12\n','lease digest mismatch'),('malformed',b'\xff','lease input invalid')):
            with self.subTest(marker=suffix):
                (self.state/f'.claim-lease-{self.pr}.json').unlink(missing_ok=True);row=self.acquire()
                marker=self.state/(f'ESCALATE-task-task-incident-{suffix}'+('.handled-test' if suffix=='handled' else ''));marker.write_bytes(raw);root=self.state/marker.name[len('ESCALATE-task-'):];root.mkdir() if suffix in ('handled','unhandled') else None
                if error:
                    with self.assertRaisesRegex(ValueError,'^'+error+'$'):self.validate(self.holder,row['token'])
                else:self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])
    def test_incident_and_recovery_digest_changes(self):
        row=self.acquire();marker=self.state/'ESCALATE-task-task-incident-x';root=self.state/'task-incident-x'
        root.mkdir();(root/'history.bundle').write_bytes(b'one');marker.write_text('incident pr=12\n')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])
        (self.state/f'.claim-lease-{self.pr}.json').unlink()
        row=self.acquire();(root/'history.bundle').write_bytes(b'two')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])
    def test_incident_exact_pr_match_avoids_1_12_collision(self):
        self.pr='1';self.holder['claim_generation']=self.generation;one=self.state/'claimlock-1';one.mkdir()
        for name,raw in [('holder',b'khalidWorks 42\n'),('generation',(self.generation+'\n').encode()),('identity.json',json.dumps(dict(pid=42,boot='boot-x',created=100.5)).encode())]:(one/name).write_bytes(raw)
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
    def test_inventory_failures_fail_closed(self):
        cases=(('reader',lambda:mock.patch('decision_inventory.read_view',side_effect=OSError('inventory unavailable'))),
               ('missing',lambda:(self.state/'decision-inventory.json').unlink()),
               ('mismatch',lambda:(self.state/'fix-round-limit').write_text('7\n')))
        for name,prepare in cases:
            with self.subTest(case=name):
                if name=='reader':
                    with prepare(),self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()
                else:
                    prepare()
                    with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()
    def test_new_generation_acquire_supersedes_old_lease_immediately(self):
        old_holder=dict(self.holder);old=self.acquire();self.generation='b'*32
        (self.claim/'generation').write_text(self.generation+'\n')
        with self.assertRaisesRegex(ValueError,'^lease superseded$'):self.validate(self.holder,old['token'])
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
    def test_identity_failure_mappings(self):
        row=self.acquire()
        from repair_lifecycle.records import read as record_read
        for filename,expected in (('generation','wrong holder'),('holder','wrong holder'),
                                  ('identity.json','claim process identity is unavailable')):
            def failed_read(path,*args,**kwargs):
                if Path(path).name==filename:raise OSError(filename+' read')
                return record_read(path,*args,**kwargs)
            with self.subTest(read=filename),mock.patch('repair_lifecycle.records.read',failed_read):
                with self.assertRaisesRegex(ValueError,'^'+expected+'$'):
                    self.validate(self.holder,row['token'])
        with self.subTest(source='lease_identity ValueError'), \
             mock.patch('repair_lifecycle.records.lease_identity',side_effect=ValueError('claim generation read')):
            with self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):
                self.validate(self.holder,row['token'])
        identity=self.claim/'identity.json'
        identity.write_text('{broken')
        with self.subTest(source='identity JSON'),self.assertRaisesRegex(
                ValueError,'^claim process identity is unavailable$'):
            self.validate(self.holder,row['token'])
        identity.write_text(json.dumps(dict(pid=42,boot='boot-x',created=100.5)))
        identity=self.claim/'identity.json';valid=json.dumps(dict(pid=42,boot='boot-x',created=100.5)).encode()
        identity.write_bytes(valid+b' '*(4097-len(valid)))
        with self.subTest(input='oversized'),self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])
        identity.unlink()
        os.mkfifo(identity)
        try:
            with self.subTest(input='FIFO'),self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])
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
    def test_replace_and_symlink_failures_preserve_lease_files(self):
        row=self.acquire();path=self.state/f'.claim-lease-{self.pr}.json';before=path.read_bytes()
        with mock.patch.object(leases.os,'replace',side_effect=OSError('injected')):
            with self.assertRaises(OSError):self.locked(leases.validate_locked,self.holder,row['token'])
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(self.validate(self.holder,row['token'])['revision'],row['revision'])
        for raw in (b'{',b'{"version":1}'):
            path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
            self.assertEqual(path.read_bytes(),raw)
        path.unlink();self.acquire();target=self.state/'target'
        target.write_bytes(path.read_bytes());path.unlink();path.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
        self.assertTrue(path.is_symlink())
if __name__=='__main__':unittest.main()
