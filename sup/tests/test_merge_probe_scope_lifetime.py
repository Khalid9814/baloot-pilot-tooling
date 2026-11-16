"""Hosted OS lifetime checks; synthetic slow reads, no verifier-result mocks.

The production Scope reader/transport positive is covered separately with real
Git. Here only the disposable pilot_git body is a sleeping effect sentinel so
worker death and the fixed guardian deadline can be observed deterministically.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import psutil

SUP=Path(__file__).resolve().parents[1]
SLOW='''import json,os,subprocess,sys
from pathlib import Path
root=Path(__file__).parent.parent
child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'])
(root/'reader.tmp').write_text(json.dumps(dict(reader=os.getpid(),child=child.pid)))
(root/'reader.tmp').replace(root/'reader.json')
child.wait()
(root/'escaped-effect').write_text('read survived its worker/deadline')
'''
WORKER='''import json,os,subprocess,sys
from pathlib import Path
root=Path(sys.argv[1]);tools=root/'tools'
args=[str(os.getpid()),str(tools/'pilot_git.py'),'-C',str(root/'repo'),'ls-tree','-rz','--full-tree','a'*40]
if sys.argv[2]=='deadline':
 code="import sys;sys.path.insert(0,sys.argv[1]);from scope_production import git_reads;git_reads.DEADLINE=1;from health_parts.merge_probe_scope_process import supervise;raise SystemExit(supervise(int(sys.argv[2]),sys.argv[3:]))"
 command=[sys.executable,'-B','-c',code,str(tools),*args]
else:command=[sys.executable,'-B',str(tools/'health_parts/merge_probe_scope_process.py'),*args]
process=subprocess.Popen(command,start_new_session=True,close_fds=True)
(root/'guardian.tmp').write_text(json.dumps(dict(pid=process.pid)))
(root/'guardian.tmp').replace(root/'guardian.json')
raise SystemExit(process.wait())
'''


class ScopeReadLifetime(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.tools=self.root/'tools';(self.root/'repo').mkdir()
        for package,names in (('health_parts',('__init__.py','merge_probe_scope_process.py')),
                              ('scope_production',('__init__.py','git_reads.py'))):
            (self.tools/package).mkdir(parents=True)
            for name in names:shutil.copy2(SUP/package/name,self.tools/package/name)
        (self.tools/'pilot_git.py').write_text(SLOW)
        self.worker=None;self.guardian=None;self.guardian_created=None
        self.addCleanup(self.stop)

    def active(self,pid):
        try:return psutil.Process(pid).status() not in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD)
        except psutil.NoSuchProcess:return False

    def until(self,predicate,seconds=5):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            if predicate():return True
            time.sleep(.02)
        return predicate()

    def start(self,mode):
        self.worker=subprocess.Popen([sys.executable,'-B','-c',WORKER,str(self.root),mode],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=True,close_fds=True)
        self.assertTrue(self.until(lambda:(self.root/'guardian.json').exists()))
        self.guardian=json.loads((self.root/'guardian.json').read_bytes())['pid']
        self.guardian_created=psutil.Process(self.guardian).create_time()
        self.assertTrue(self.until(lambda:(self.root/'reader.json').exists()))
        observed=json.loads((self.root/'reader.json').read_bytes())
        self.assertNotEqual(os.getpgid(self.guardian),os.getpgid(self.worker.pid))
        self.assertEqual(os.getpgid(observed['reader']),self.guardian)
        self.assertEqual(os.getpgid(observed['child']),self.guardian)
        return observed

    def stop(self):
        if self.worker is not None:
            if self.worker.poll() is None:self.worker.kill()
            self.worker.wait(timeout=5)
        if self.guardian is not None:
            try:
                current=psutil.Process(self.guardian)
                if current.create_time()==self.guardian_created and os.getpgid(self.guardian)==self.guardian:
                    os.killpg(self.guardian,signal.SIGKILL)
            except (psutil.NoSuchProcess,ProcessLookupError):pass

    def test_sigkill_of_worker_terminates_separate_scope_group_and_grandchild(self):
        observed=self.start('worker-death')
        self.worker.kill();self.worker.wait(timeout=5)
        self.assertTrue(self.until(lambda:all(not self.active(pid) for pid in
            (self.guardian,observed['reader'],observed['child']))))
        self.assertFalse((self.root/'escaped-effect').exists())

    def test_guardian_deadline_terminates_read_group_while_original_worker_waits(self):
        # Shorten only the disposable guardian's deadline; production stays120s.
        observed=self.start('deadline')
        self.assertEqual(self.worker.wait(timeout=5),247)
        self.assertTrue(self.until(lambda:all(not self.active(pid) for pid in
            (self.guardian,observed['reader'],observed['child']))))
        self.assertFalse((self.root/'escaped-effect').exists())

    def test_different_worker_parent_refuses_before_starting_read(self):
        result=subprocess.run([sys.executable,'-B',str(self.tools/'health_parts/merge_probe_scope_process.py'),
            '1',str(self.tools/'pilot_git.py'),'-C',str(self.root/'repo'),'ls-tree','-rz','--full-tree','a'*40],
            start_new_session=True,capture_output=True,text=True,timeout=5)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('original worker parent required',result.stderr)
        self.assertFalse((self.root/'reader.json').exists())
        self.assertFalse((self.root/'escaped-effect').exists())


if __name__=='__main__':unittest.main()
