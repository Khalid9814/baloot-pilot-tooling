import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import base64
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import claim_snapshot as leases
from pr_lifecycle import claim_mutex


class ClaimSnapshotRevision(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.pr='12';self.claim=self.state/f'claimlock-{self.pr}';self.claim.mkdir()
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

    def test_locked_api_and_public_wrapper(self):
        first=self.acquire();checked=self.validate(self.holder,first['token'])
        self.assertEqual(first['revision'],checked['revision'])
        with mock.patch.object(leases,'claim_mutex',wraps=claim_mutex) as mutex:
            renewed=leases.renew(self.state,self.pr,self.holder,first['token']);self.assertEqual(mutex.call_count,1)
        self.assertEqual(renewed['revision'],first['revision'])
        released=self.locked(leases.release_locked,self.holder,first['token']);self.assertTrue(released['released'])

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
        with self.assertRaisesRegex(ValueError,'^lease expired$'):
            self.locked(leases.renew_locked,self.holder,row['token'])

    def test_counter_increases_after_expiry(self):
        row=self.acquire();self.now=row['expires_at_ns']
        fresh=self.acquire();self.assertGreater(fresh['revision'],row['revision'])

    def test_renewal_cap_and_rollback(self):
        row=self.acquire();cap=json.loads((self.state/f'.claim-lease-{self.pr}.json').read_text())['max_expires_at_ns'];renewed=row
        # Advance inside each TTL; each renewal extends the deadline until the fixed cap.
        self.assertLess(row['expires_at_ns'],cap);renewals=0
        while renewed['expires_at_ns']<cap:
            self.now=min(renewed['expires_at_ns']-1,self.now+leases.LEASE_TTL_NS-1)
            renewed=self.locked(leases.renew_locked,self.holder,row['token']);renewals+=1
        self.assertGreater(renewals,0)
        self.assertEqual(renewed['expires_at_ns'],cap)
        self.now=cap
        with self.assertRaisesRegex(ValueError,'^lease expired$'):
            self.locked(leases.renew_locked,self.holder,row['token'])
        last=json.loads((self.state/f'.claim-lease-{self.pr}.json').read_text())['last_server_time_ns']
        self.now=last-1
        with self.assertRaisesRegex(ValueError,'^lease clock rolled back$'):self.validate(self.holder,row['token'])

    def test_digest_required(self):
        row=self.acquire();path=self.state/'required-12.txt';path.write_bytes(b'file.py\ttext\n')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_digest_owner_scope(self):
        row=self.acquire();path=self.state/'owner-scope-12';path.write_bytes(b'{"operation":"scope"}')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

    def test_digest_amendment(self):
        row=self.acquire();(self.state/'packet-amendment-12.json').write_text('{"version":1}')
        with self.assertRaisesRegex(ValueError,'^lease digest mismatch$'):self.validate(self.holder,row['token'])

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
        row=self.acquire();decision=self.state/'fix-round-limit';decision.symlink_to(self.state/'missing')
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

    def test_recovery_walk_errors_and_inventory_fail_closed(self):
        row=self.acquire();marker=self.state/'ESCALATE-task-task-incident-unreadable';marker.write_text('incident pr=12')
        (self.state/'task-incident-unreadable').mkdir()
        original_walk=os.walk;calls=[0]
        def failed_walk(*args,**kwargs):
            calls[0]+=1
            if calls[0]==1:return original_walk(*args,**kwargs)
            kwargs['onerror'](PermissionError('unreadable'));return iter(())
        with mock.patch.object(leases.os,'walk',failed_walk),self.assertRaisesRegex(ValueError,'^lease input unreadable$'):
            self.validate(self.holder,row['token'])
        self.locked(leases.release_locked,self.holder,row['token'])
        with mock.patch('decision_inventory.snapshot_locked',side_effect=OSError('inventory unavailable')):
            with self.assertRaisesRegex(ValueError,'^decision inventory unavailable$'):self.acquire()

    def test_generation_supersedes(self):
        row=self.acquire();self.generation='c'*32;(self.claim/'generation').write_text(self.generation+'\n')
        wrong=dict(self.holder,host='sknana',claim_generation='d'*32)
        with self.assertRaisesRegex(ValueError,'^lease superseded$'):self.validate(wrong,'wrong')

    def test_active_acquire_refuses_and_expiry_allows_new_lease(self):
        row=self.acquire()
        with self.assertRaisesRegex(ValueError,'^lease already held$'):self.acquire()
        self.now=row['expires_at_ns'];fresh=self.acquire();self.assertGreater(fresh['revision'],row['revision'])

    def test_release_then_sync_keeps_counter_and_release_ignores_digest(self):
        row=self.acquire();(self.state/'required-12.txt').write_text('changed')
        released=self.locked(leases.release_locked,self.holder,row['token']);self.assertTrue(released['released'])
        record=json.loads((self.state/'.claim-lease-12.json').read_text())
        from state_generation import selected
        self.assertFalse(selected('.claim-lease-12.json'));self.assertEqual(record['revision'],row['revision'])
        self.assertIsNone(record['token_sha256']);self.assertIsNone(record['holder'])

    def test_identity_failure_mappings(self):
        row=self.acquire()
        with mock.patch('repair_lifecycle.records.lease_identity',side_effect=ValueError('claim generation read')):
            with self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])
        original=Path.read_text
        def read_text(path,*args,**kwargs):
            if path.name=='generation':raise OSError('generation read')
            return original(path,*args,**kwargs)
        with mock.patch.object(Path,'read_text',read_text):
            with self.assertRaisesRegex(ValueError,'^wrong holder$'):self.validate(self.holder,row['token'])
        original=Path.read_bytes
        def read_bytes(path):
            if path.name=='identity.json':raise OSError('identity read')
            return original(path)
        with mock.patch.object(Path,'read_bytes',read_bytes):
            with self.assertRaisesRegex(ValueError,'^claim process identity is unavailable$'):self.validate(self.holder,row['token'])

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
        path=self.state/f'.claim-lease-{self.pr}.json';target=self.state/'target';target.write_text('{}');path.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'^lease corrupt$'):self.acquire()
        self.assertTrue(path.is_symlink())

    def test_cli_contract_malformed_inputs_commands_and_legacy_install(self):
        script=Path(leases.__file__);env=dict(os.environ);env.pop('PYTHONPATH',None)
        def run(op,payload,args=()):
            return subprocess.run([sys.executable,'-B',str(script),op,str(self.state),self.pr,*args],
                                  input=payload,capture_output=True,env=env,timeout=10)
        good={'holder':self.holder};proc=run('acquire',json.dumps(good).encode())
        self.assertEqual(proc.returncode,0,proc.stderr);token=json.loads(proc.stdout)['token']
        for op,obj in [('renew',dict(good,token=token)),('validate',dict(good,token=token)),('release',dict(good,token=token))]:
            with self.subTest(command=op):self.assertEqual(run(op,json.dumps(obj).encode()).returncode,0)
        malformed=[('malformed JSON',b'{'),('UnicodeDecodeError',b'\xff'),('RecursionError',b'['*2000+b']'*2000),
                    ('unknown op',json.dumps(dict(op='bogus',holder=self.holder)).encode()),
                    ('missing field',b'{}'),('extra field',json.dumps(dict(good,extra=1)).encode()),
                    ('missing token',json.dumps(good).encode())]
        for label,payload in malformed:
            with self.subTest(input=label):
                result=run('renew' if label=='missing token' else 'acquire',payload)
                self.assertEqual((result.returncode,result.stderr.decode().strip(),result.stdout),(1,'lease request invalid',b''))
        client_time=run('acquire',json.dumps(good).encode(),('--unused','--now'))
        self.assertEqual((client_time.returncode,client_time.stderr.decode().strip()),(1,'client time refused'))
        time_input=run('acquire',json.dumps(dict(good,time=1)).encode())
        self.assertEqual((time_input.returncode,time_input.stderr.decode().strip()),(1,'client time refused'))
        snap=self.state.parent/'legacy.json';snap.write_text('{}')
        def record(raw):return dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest(),mtime_ns=0)
        records={'evidence-12.md':record(b'evidence'), 'evidence-12.md.identity.json':record(b'{}')}
        snap.write_text(json.dumps(dict(pr='12',records=records,sha256=leases.digest(json.dumps(records,sort_keys=True).encode()))))
        legacy=subprocess.run([sys.executable,'-B',str(script),str(snap),str(self.state),'12'],capture_output=True,env=env,timeout=10)
        self.assertEqual((legacy.returncode,legacy.stderr),(0,b''))

    def test_cli_bounded_mutex_refusal(self):
        code=('import fcntl,sys;f=open(sys.argv[1],"w");fcntl.flock(f,fcntl.LOCK_EX);'
              'print("locked",flush=True);sys.stdin.read()')
        child=subprocess.Popen([sys.executable,'-c',code,str(self.state/'.claimlock.mutex')],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        self.assertEqual(child.stdout.readline().strip(),'locked')
        tick=[0]
        def monotonic():tick[0]+=1;return tick[0]
        with mock.patch.object(leases.time,'monotonic',monotonic),mock.patch.object(leases.time,'sleep',lambda _:None):
            with self.assertRaisesRegex(ValueError,'^claim mutex busy$'):
                with leases._cli_mutex(self.state):pass
        child.stdin.close();child.wait(timeout=3);child.stdout.close()


if __name__=='__main__':unittest.main()
