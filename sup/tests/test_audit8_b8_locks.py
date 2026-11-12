"""Restart behavior of multi-path plan locks, including real SIGKILL windows."""
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_locks import Locks, resolved_problems


class CrashLocks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.locks = self.make()

    def make(self, prs=None):
        return Locks(self.root, 100000, prs or [], lambda n: 'OPEN', lambda sid: True)

    def crash_after_first_record(self, operation):
        script = '''import os,signal,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from plan_locks import Locks
locks=Locks(sys.argv[2],100000,[],lambda n:'OPEN',lambda sid:True)
replace=os.replace
count=0
def crash(src,dst):
 global count
 replace(src,dst)
 if str(dst).endswith('.json'):
  count+=1
  if count==1:os.kill(os.getpid(),signal.SIGKILL)
os.replace=crash
''' + operation
        result = subprocess.run([sys.executable, '-c', script, str(SUP), str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, -9, result.stderr)

    def test_F186_killed_acquisition_restarts_without_uncommitted_reservation(self):
        self.crash_after_first_record("locks.acquire('S',['A','B'])\n")
        rows = self.make().records()
        # G144: a crash before reservation commit cannot admit either path.
        self.assertEqual(rows, [])
        self.assertFalse((self.root / '.pending').exists())
        self.assertTrue(self.make().acquire('NEXT', ['A', 'B']))

    def test_F186_killed_binding_restarts_with_whole_binding(self):
        self.locks.acquire('S', ['A', 'B'])
        self.crash_after_first_record("locks.bind('S',22)\n")
        self.assertEqual([row['pr'] for _, row in self.make().records()], [22, 22])

    def test_F186_stale_predictable_temp_does_not_poison_binding(self):
        self.locks.acquire('S', ['A'])
        self.locks.path('A').with_suffix('.tmp').write_text('abandoned temp')
        self.locks.bind('S', 22)
        self.assertEqual(self.locks.records()[0][1]['pr'], 22)

    def test_F186_inferred_binding_preserves_valid_record_when_replace_fails(self):
        self.locks.acquire('S', ['A'])
        before = self.locks.path('A').read_bytes()
        locks = self.make([dict(number=22, title='fix (S)', files=['A'])])
        with patch('plan_locks.os.replace', side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):
                locks.recover()
        self.assertEqual(self.locks.path('A').read_bytes(), before)
        self.assertIsNone(json.loads(before)['pr'])

    def test_F164_measured_legacy_shrink_is_admissible(self):
        self.assertEqual(resolved_problems({'slices': []}, {}, ['large.ts'], lambda p: 3000, {'large.ts': -1000}), [])
        self.assertTrue(resolved_problems({'slices': []}, {}, ['new.ts'], lambda p: 590, {'new.ts': 20}))
        self.assertTrue(resolved_problems({'slices': []}, {}, ['large.ts'], lambda p: 3000, {'large.ts': 1}))


if __name__ == '__main__':
    unittest.main()
