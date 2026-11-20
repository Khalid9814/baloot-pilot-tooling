"""Final task release is bound to the central source generation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import code_generation


class TaskCustodyGenerationGuard(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);pilot=self.root/'baloot-autopilot3';pilot.mkdir()
        self.state=pilot/'baloot-state';self.state.mkdir()
        (pilot/'tracked.py').write_text('value = 1\n')
        subprocess.run(['git','init','-q',str(pilot)],check=True)
        subprocess.run(['git','-C',str(pilot),'-c','user.name=Fixture','-c',
                        'user.email=fixture@example.invalid','add','.'],check=True)
        subprocess.run(['git','-C',str(pilot),'-c','user.name=Fixture','-c',
                        'user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
        self.env=dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',
                      PYTHONDONTWRITEBYTECODE='1',TASK_CUSTODY_CONTEXT='')
    def cli(self,*args,input=None,check=True):
        return subprocess.run([sys.executable,'-B',str(SUP/'task_custody.py'),*map(str,args)],
            input=input,text=True,capture_output=True,env=self.env,check=check)
    def reserve(self):
        identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                      created=1,observed=1)
        result=self.cli('reserve',self.state,'khalidWorks',os.getpid(),json.dumps(identity),
                        input='TASK_CODE: TASK-239\n')
        return json.loads(result.stdout)
    def update(self,lease,phase):
        return self.cli('update',self.state,'TASK-239',lease['generation'],
                        json.dumps(dict(phase=phase)),check=False)

    def test_reservation_records_authoritative_source_generation(self):
        lease=self.reserve()
        self.assertEqual(lease['source_generation'],code_generation.source_generation(self.root)['generation'])
        self.assertEqual(lease['source_generation_status'],'pinned')
        self.assertNotEqual(lease['generation'],lease['source_generation'])

    def test_reservation_without_source_is_generation_unpinned(self):
        state=self.root/'unavailable-root'/'unavailable'/'baloot-state';state.mkdir(parents=True)
        self.state=state
        lease=self.reserve()
        self.assertIsNone(lease['source_generation'])
        self.assertEqual(lease['source_generation_status'],'generation-unpinned')

    def test_reservation_timeout_is_generation_unpinned(self):
        import task_custody
        identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                      created=1,observed=1)
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired(['git'],10)):
            lease=task_custody.reserve(self.state,'TASK_CODE: TASK-239\n','khalidWorks',
                                       os.getpid(),identity)
        self.assertIsNone(lease['source_generation'])
        self.assertEqual(lease['source_generation_status'],'generation-unpinned')

    def test_bound_generation_match_and_mismatch(self):
        lease=self.reserve()
        self.assertEqual(self.update(lease,'bound').returncode,0)
        # A fresh reservation proves the changed source is refused and remains reserved.
        other=self.root/'baloot-autopilot3'/'second-state';other.mkdir()
        self.state=other
        lease=self.reserve()
        (self.root/'baloot-autopilot3'/'tracked.py').write_text('value = 2\n')
        result=self.update(lease,'bound')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('tooling generation changed before task release',result.stderr)
        row=json.loads((self.state/'task-leases/TASK-239.json').read_text())
        self.assertEqual(row['phase'],'reserved')

    def test_generation_change_while_waiting_for_release_lock_refuses_bound(self):
        lease=self.reserve()
        mutex=self.state/'.claimlock.mutex'
        lock=mutex.open('a')
        import fcntl
        fcntl.flock(lock,fcntl.LOCK_EX)
        process=subprocess.Popen(
            [sys.executable,'-B',str(SUP/'task_custody.py'),'update',str(self.state),
             'TASK-239',lease['generation'],json.dumps(dict(phase='bound'))],
            text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=self.env)
        try:
            marker=f'-> FLOCK  ADVISORY  WRITE {process.pid} '
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                try:locks=Path('/proc/locks').read_text()
                except OSError:locks=''
                if any(marker in line for line in locks.splitlines()):
                    break
                if process.poll() is not None:
                    self.fail('update CLI exited before blocking on the mutex')
            else:
                self.fail('update CLI did not appear as a blocked flock waiter in /proc/locks')
            (self.root/'baloot-autopilot3'/'tracked.py').write_text('value = 2\n')
        finally:
            fcntl.flock(lock,fcntl.LOCK_UN)
            lock.close()
            if process.poll() is None:process.communicate(timeout=10)
        stdout,stderr=process.communicate(timeout=10)
        self.assertNotEqual(process.returncode,0,stdout)
        self.assertIn('tooling generation changed before task release',stderr)
        row=json.loads((self.state/'task-leases/TASK-239.json').read_text())
        self.assertEqual(row['phase'],'reserved')

    def test_generation_unpinned_bound_is_allowed(self):
        self.state=self.root/'unavailable-root'/'unavailable'/'baloot-state';self.state.mkdir(parents=True)
        lease=self.reserve()
        self.assertEqual(self.update(lease,'bound').returncode,0)

    def test_generation_change_does_not_block_recovery_or_incident_custody(self):
        lease=self.reserve()
        (self.root/'baloot-autopilot3'/'tracked.py').write_text('value = 2\n')
        self.assertEqual(self.update(lease,'recovery-required').returncode,0)
        lease=json.loads((self.state/'task-leases/TASK-239.json').read_text())
        result=self.cli('update',self.state,'TASK-239',lease['generation'],
                        json.dumps(dict(phase='terminal-held',incident='fixture-incident')),check=False)
        self.assertEqual(result.returncode,0,result.stderr)


if __name__=='__main__':unittest.main()
