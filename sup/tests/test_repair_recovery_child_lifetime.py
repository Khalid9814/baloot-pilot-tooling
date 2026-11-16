"""A killed initial-next process cannot release its still-running git child."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
import psutil
from sup.tests import repair_parent_restart_fixture as fixture
from repair_lifecycle import creation_recovery as recovery
from resource_lifetime import lock_path

GIT=r'''import json,os,subprocess,sys,time
from pathlib import Path
root=Path(os.environ['CHILD_TEST_ROOT']);args=sys.argv[1:];mode=os.environ['CHILD_TEST_MODE']
block=(mode=='fetch' and 'fetch' in args or mode=='stage' and 'add' in args or
       mode=='indexed-check' and 'diff' in args and '--cached' in args and '--quiet' in args)
if not block:os.execv(os.environ['CHILD_TEST_GIT'],[os.environ['CHILD_TEST_GIT'],*args])
(root/'git-child.json').write_text(json.dumps(dict(pid=os.getpid(),args=args)))
(root/'git-child-ready').touch()
while not (root/'release-git-child').exists():time.sleep(.01)
result=subprocess.run([os.environ['CHILD_TEST_GIT'],*args])
(root/'git-child-finished').write_text(str(result.returncode))
raise SystemExit(result.returncode)
'''

PARENT=r'''import os,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import task_custody,integration_scope
from repair_lifecycle.creation_recovery import inherited_run_fds
state=Path(sys.argv[2]);time.time=lambda:1061

def authority(state,repo,row):
    integration_scope.stage(repo,['x'],resource_fds=inherited_run_fds())
print(task_custody.initial_next(state,'1',authority=authority,recovery_pid=os.getpid()))
'''


class RecoveryChildLifetime(unittest.TestCase):
    def test_actual_fetch_stage_and_indexed_check_children_keep_ex_after_parent_kill(self):
        for mode in ('fetch','stage','indexed-check'):
            with self.subTest(mode=mode):
                case=fixture.parent(self);first=fixture.start(case);fixture.finish(self,first)
                self.assertEqual((case.row()['status'],case.row()['attempt']),('pending',1))
                taskpath=case.state/'task-leases/S1.json';task=taskpath.read_bytes();job=case.job.read_bytes()
                if mode!='fetch':(case.repo/'x').write_text('next scoped writer bytes')
                if mode=='indexed-check':
                    (case.repo/'outside').write_text('out-of-scope index fixture')
                    case.git('add','outside')
                directory=case.root/'git-barrier';directory.mkdir()
                script=directory/'git';script.write_text('#!'+sys.executable+'\n'+GIT);script.chmod(0o755)
                env=dict(case.env,PATH=str(directory)+':'+case.env['PATH'],CHILD_TEST_ROOT=str(case.root),
                         CHILD_TEST_MODE=mode,CHILD_TEST_GIT=shutil.which('git'))
                log=case.root/'recovery-child.log';child=None;parent=None
                try:
                    with log.open('w') as output:
                        parent=subprocess.Popen([sys.executable,'-c',PARENT,str(fixture.SUP),str(case.state)],
                                                cwd=case.repo,env=env,stdout=output,stderr=output)
                    deadline=time.monotonic()+30
                    while not (case.root/'git-child-ready').exists() and time.monotonic()<deadline:
                        if parent.poll() is not None:break
                        time.sleep(.01)
                    self.assertTrue((case.root/'git-child-ready').exists(),log.read_text())
                    observed=json.loads((case.root/'git-child.json').read_bytes());child=psutil.Process(observed['pid'])
                    identity=child.create_time()
                    parent.kill();parent.wait(timeout=5)
                    self.assertEqual(parent.returncode,-9)
                    self.assertEqual(child.create_time(),identity)
                    self.assertNotEqual(child.status(),psutil.STATUS_ZOMBIE)
                    # This is the same persistent run lock used by production
                    # recovery; it must remain held by the actual git child.
                    with lock_path(case.run).open('a') as probe:
                        with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with self.assertRaises(recovery.Busy):
                        with recovery.admission(case.state,case.row(),json.loads(task),os.getpid()):
                            self.fail('a new recovery overlapped the surviving git child')
                    self.assertEqual(taskpath.read_bytes(),task)
                    self.assertEqual(case.job.read_bytes(),job)
                    self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
                    self.assertEqual(len(fixture.posts(case)),1)
                finally:
                    (case.root/'release-git-child').touch()
                    if parent is not None and parent.poll() is None:parent.kill();parent.wait(timeout=5)
                    deadline=time.monotonic()+10
                    while child is not None and time.monotonic()<deadline:
                        try:
                            if child.create_time()!=identity or child.status()==psutil.STATUS_ZOMBIE:break
                        except psutil.NoSuchProcess:break
                        time.sleep(.01)
                    if child is not None:
                        try:
                            if child.create_time()==identity and child.status()!=psutil.STATUS_ZOMBIE:child.kill()
                        except psutil.NoSuchProcess:pass
                self.assertTrue((case.root/'git-child-finished').exists(),log.read_text())
                with recovery.admission(case.state,case.row(),json.loads(task),os.getpid()):pass
                self.assertEqual(taskpath.read_bytes(),task)
                self.assertEqual(case.job.read_bytes(),job)
                self.assertEqual(recovery.inherited_run_fds(),())
                if mode=='stage':self.assertEqual(case.git('diff','--cached','--name-only'),'x')
