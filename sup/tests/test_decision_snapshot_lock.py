"""F12: a decision snapshot must not observe half a writer transaction."""
import base64
import fcntl
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from decision_inventory import snapshot, reconcile, verified, publish_current, run_mutation
from decision_inventory import read_view


class DecisionSnapshotLock(unittest.TestCase):
    def test_publish_callback_uses_inherited_mutex_and_one_generation(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);(state/'.claimlock.mutex').touch()
            probe=os.open(state/'.claimlock.mutex',os.O_RDWR)
            def mutation():
                with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
                (state/'fix-round-limit').write_bytes(b'9')
            row=publish_current(state,mutation)
            fcntl.flock(probe,fcntl.LOCK_UN);os.close(probe)
            self.assertEqual(row,snapshot(state))
            self.assertTrue(verified(state,'fix-round-limit'))

    def test_observer_cannot_pair_mutated_bytes_with_old_inventory(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);publish_current(state)
            changed=threading.Event();resume=threading.Event();read_done=threading.Event();observed=[]
            def mutation():
                (state/'fix-round-limit').write_bytes(b'new')
                changed.set()
                if not resume.wait(5):raise AssertionError('writer was not resumed')
            writer=threading.Thread(target=lambda:publish_current(state,mutation))
            def reader():
                observed.append(read_view(state));read_done.set()
            writer.start()
            self.assertTrue(changed.wait(2))
            reader_thread=threading.Thread(target=reader);reader_thread.start()
            try:self.assertFalse(read_done.wait(.1),'reader returned while mutation held the mutex')
            finally:resume.set()
            writer.join(5);reader_thread.join(5)
            self.assertFalse(writer.is_alive());self.assertFalse(reader_thread.is_alive())
            self.assertEqual(observed[0].lookup('fix-round-limit'),b'new')

    def test_command_writer_publishes_success_and_preserves_command_status(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);publish_current(state)
            code='from pathlib import Path;Path(__import__("sys").argv[1],"fix-round-limit").write_bytes(b"4")'
            self.assertEqual(run_mutation(state,[sys.executable,'-B','-c',code,td]),0)
            self.assertTrue(verified(state,'fix-round-limit'))
            failure='import sys;sys.exit(17)'
            self.assertEqual(run_mutation(state,[sys.executable,'-B','-c',failure]),17)
            self.assertFalse((state/'decision-inventory.json').exists())

    def test_command_writer_publication_failure_refuses_and_invalidates(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);publish_current(state)
            code='from pathlib import Path;Path(__import__("sys").argv[1],"fix-round-limit").write_bytes(b"4")'
            refusal=io.StringIO()
            with patch('pr_lifecycle.save',side_effect=OSError('disk full')),patch('sys.stderr',refusal):
                self.assertEqual(run_mutation(state,[sys.executable,'-B','-c',code,td]),1)
            self.assertEqual(refusal.getvalue(),'decision inventory publication failed; refusing\n')
            self.assertFalse((state/'decision-inventory.json').exists())

    def test_snapshot_waits_for_shared_writer_transaction(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'fix-round-limit').write_text('5')
            (root/'focus-only.txt').write_text('OLD')
            with (root/'.claimlock.mutex').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                (root/'fix-round-limit').write_text('7')
                script='import sys,json;sys.path.insert(0,sys.argv[1]);from decision_inventory import snapshot;print("ready",flush=True);print(json.dumps(snapshot(sys.argv[2])),flush=True)'
                proc=subprocess.Popen([sys.executable,'-c',script,str(SUP),td],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                try:
                    self.assertEqual(proc.stdout.readline().strip(),'ready')
                    try:
                        result=proc.communicate(timeout=.2)
                    except subprocess.TimeoutExpired:
                        result=None
                    (root/'focus-only.txt').write_text('NEW')
                    fcntl.flock(lock,fcntl.LOCK_UN)
                    output,error=result if result is not None else proc.communicate(timeout=5)
                    self.assertEqual(proc.returncode,0,error)
                    row=json.loads(output)
                    decoded={k:base64.b64decode(v).decode() for k,v in row['files'].items()}
                    self.assertEqual(decoded,{'fix-round-limit':'7','focus-only.txt':'NEW'})
                finally:
                    if proc.poll() is None:proc.kill();proc.communicate()

    def test_snapshot_keeps_digest_absence_and_reconciliation_contract(self):
        with tempfile.TemporaryDirectory() as central,tempfile.TemporaryDirectory() as worker:
            state=Path(central);(state/'fix-round-limit').write_text('5')
            (state/'unrelated').write_text('not a decision')
            row=snapshot(state);reconcile(worker,row)
            self.assertEqual(set(row['files']),{'fix-round-limit'})
            self.assertTrue(verified(worker,'fix-round-limit'))
            (state/'fix-round-limit').unlink()
            reconcile(worker,snapshot(state))
            self.assertFalse((Path(worker)/'fix-round-limit').exists())

    def test_symlink_decision_remains_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td);(state/'other').write_text('5')
            (state/'fix-round-limit').symlink_to(state/'other')
            with self.assertRaises(ValueError):snapshot(state)


if __name__=='__main__':unittest.main()
