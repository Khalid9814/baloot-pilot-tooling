"""Hosted-only real GO, escaped child and foreign descriptor drain journeys."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
import psutil
from sup.tests.task_publication_fixture import PublicationFixture


class ConnectedRunDrain(unittest.TestCase):
    def fixture(self):
        f=PublicationFixture(self);f.bind();return f

    @staticmethod
    def save(f,value):
        path=f.state/'task-publications'/f.task['generation']/(value['id']+'.json')
        path.write_text(json.dumps(value)) # Explicit refusal-only corrupted fixture.

    def test_completed_label_cannot_hide_a_real_living_registered_publisher(self):
        f=self.fixture();coordinator=f.launch(bound=True,mode='wait');f.effect()
        original=f.rows()[0];self.save(f,dict(original,phase='completed'))
        held=f.drain()
        self.assertNotEqual(held.returncode,0)
        self.assertIn('live or unknown',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        self.save(f,original);f.release.touch()
        stdout,stderr=coordinator.communicate(timeout=10)
        self.assertEqual(coordinator.returncode,0,stdout+stderr)
        self.assertEqual(f.drain().returncode,0)

    def test_completed_leader_with_detached_actual_child_holds_the_full_run_census(self):
        f=self.fixture();coordinator=f.launch(bound=True,mode='detach')
        effect=f.effect()
        path=Path(str(f.marker)+'.descendant')
        descendant=f.wait(lambda:json.loads(path.read_bytes()) if path.exists() else None,'detached child')
        stdout,stderr=coordinator.communicate(timeout=10)
        self.assertEqual(coordinator.returncode,0,stdout+stderr)
        self.assertNotEqual(descendant['group'],effect['group'])
        self.assertEqual(f.rows()[0]['phase'],'completed')
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('live or unknown',held.stderr)
        f.release.touch()
        f.wait(lambda:not psutil.pid_exists(descendant['pid']) or
               psutil.Process(descendant['pid']).status()==psutil.STATUS_ZOMBIE,'detached child exit')
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_unregistered_process_holding_actual_run_fd_blocks_completed_receipt(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        child=subprocess.Popen([sys.executable,'-B','-c','import sys; sys.stdin.buffer.read(1)'],
            cwd=f.tree,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=True,pass_fds=f.resource_fds)
        try:
            held=f.drain();self.assertNotEqual(held.returncode,0)
            self.assertIn('live or unknown',held.stderr)
        finally:
            child.terminate();child.wait(timeout=10);child.stdin.close()
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_missing_original_go_receipt_cannot_be_replaced_by_a_completed_label(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        row=f.rows()[0];path=f.state/'.task-close/task-effect-go'/(row['id']+'.json')
        retained=path.read_bytes();path.unlink()
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('original code-owned Task GO receipt',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        path.write_bytes(retained)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_resealed_controller_fd_json_cannot_exempt_a_foreign_or_missing_kernel_fd(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        row=f.rows()[0];changed=copy.deepcopy(row);changed['producer_binding']['source_fd']=999999
        # A matching digest is not authority: actual retained kernel FD must exist.
        from repair_lifecycle.records import digest
        changed['producer_binding_sha256']=digest(changed['producer_binding']);self.save(f,changed)
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('idle GO controller custody',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        self.save(f,row)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)
