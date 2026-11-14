"""F12: a decision snapshot must not observe half a writer transaction."""
import base64
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from decision_inventory import snapshot, reconcile, verified


class DecisionSnapshotLock(unittest.TestCase):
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
