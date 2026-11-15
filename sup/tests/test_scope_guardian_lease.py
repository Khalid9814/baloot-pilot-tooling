"""Hosted process-tree lease check; payload is a local fixture, never a model."""
import os
import sys
from pathlib import Path
import unittest
from sup.tests.scope_transaction_fixture import TransactionFixture


class ScopeGuardianLease(unittest.TestCase):
    def setUp(self):
        self.f=TransactionFixture();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def test_guardian_retains_lease_until_interrupted_owned_tree_is_reaped(self):
        import fcntl
        import subprocess
        import time
        import psutil
        from sup.tests.scope_transaction_fixture import SUP
        lock_path=self.f.root/'owned.lock';ready=self.f.root/'ready';child_pid=self.f.root/'child.pid'
        payload=("from pathlib import Path;import os,time;"+
                 "assert not any(os.path.realpath('/proc/self/fd/'+n)=="+repr(str(lock_path))+" for n in os.listdir('/proc/self/fd')), 'lease leaked to payload';"+
                 "Path("+repr(str(child_pid))+").write_text(str(os.getpid()));time.sleep(30)")
        source=("import os,sys,time,fcntl\nfrom pathlib import Path\nsys.path.insert(0,"+repr(str(SUP))+")\n"
                "import isolate\nf=open("+repr(str(lock_path))+",'a');fcntl.flock(f,fcntl.LOCK_EX)\n"
                "p=isolate.guarded_popen([sys.executable,'-c',"+repr(payload)+"],pass_fds=(f.fileno(),))\n"
                "f.close();Path("+repr(str(ready))+").write_text(str(p.pid));time.sleep(30)\n")
        parent=subprocess.Popen([sys.executable,'-c',source],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+15
            while not (ready.exists() and child_pid.exists()) and time.monotonic()<deadline:
                if parent.poll() is not None:break
                time.sleep(.02)
            self.assertTrue(ready.exists() and child_pid.exists(),'owned fixture did not initialize')
            child=psutil.Process(int(child_pid.read_text()));created=child.create_time()
            with lock_path.open('a') as observer:
                with self.assertRaises(BlockingIOError):fcntl.flock(observer,fcntl.LOCK_EX|fcntl.LOCK_NB)
                parent.kill();parent.wait(timeout=10)
                deadline=time.monotonic()+15;acquired=False
                while time.monotonic()<deadline:
                    try:fcntl.flock(observer,fcntl.LOCK_EX|fcntl.LOCK_NB);acquired=True;break
                    except BlockingIOError:time.sleep(.02)
                self.assertTrue(acquired,'guardian did not release lease after reaping')
            self.assertFalse(child.is_running() and child.create_time()==created,'lease released while owned child remained alive')
        finally:
            if parent.poll() is None:parent.kill();parent.wait(timeout=10)
            if parent.stderr:parent.stderr.close()


    def test_invalid_descriptor_refuses_before_guardian_spawn(self):
        from unittest.mock import patch
        import isolate
        for descriptors in ((1,),(-1,),(True,)):
            with self.subTest(descriptors=descriptors),patch.object(isolate.subprocess,'Popen') as spawn:
                with self.assertRaisesRegex(ValueError,'guardian lease descriptor'):
                    isolate.guarded_popen([sys.executable,'-c','pass'],pass_fds=descriptors)
                spawn.assert_not_called()

    def test_scoped_runner_preserves_lock_descriptors_and_failure_diagnostics(self):
        import json
        from unittest.mock import patch
        from isolate_parts import scope_runner,scope_contract
        raw=scope_contract.encoded(dict(version=1,kind='SCOPED_ANALYSIS',nonce='a'*32,
            base='b'*40,agent='Codex',model='fixture-model',stage='discover',request={'base':'b'*40}))
        with (self.f.root/'lease.lock').open('a') as lock:
            with patch.object(scope_runner,'run_owned',side_effect=ValueError('before model launch')) as owned:
                with self.assertRaisesRegex(ValueError,'retained attempt'):
                    scope_runner.invoke(raw,state=self.f.root,base='b'*40,agent='Codex',model='fixture-model',lock_fds=(lock.fileno(),))
                self.assertEqual(owned.call_args.kwargs['lock_fds'],(lock.fileno(),))
        attempt=next((self.f.root/'scope-isolation-attempts').iterdir())
        self.assertEqual((attempt/'request.json').read_bytes(),raw)
        self.assertIn('before model launch',(attempt/'failure.txt').read_text())
