"""Real-process coverage for bounded publication lock acquisition."""
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_locks import Locks


class PlanLockDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        Locks(self.root, int(time.time()), [], lambda _: 'OPEN', lambda _: True).acquire(
            'deadline-slice', ['deadline.py'])

    def snapshot(self):
        return {path.name: path.read_bytes() for path in self.root.glob('*.json')}

    def bind(self, timeout=5):
        return subprocess.run(
            [sys.executable, str(SUP / 'plan-bind-locks.py'), 'deadline-slice', '42',
             '--locks', str(self.root)], capture_output=True, text=True, timeout=timeout)

    def test_bind_cli_refuses_after_deadline_without_changing_records(self):
        before = self.snapshot()
        with (self.root / '.choose.lock').open('a') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            started = time.monotonic()
            result = self.bind()
            elapsed = time.monotonic() - started
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('publication lock acquisition timed out', result.stderr)
        self.assertGreaterEqual(elapsed, 1.8)
        self.assertLess(elapsed, 4.0)
        self.assertEqual(self.snapshot(), before)

    def test_bind_cli_succeeds_when_holder_releases_before_deadline(self):
        holder = (self.root / '.choose.lock').open('a')
        fcntl.flock(holder, fcntl.LOCK_EX)
        release = threading.Timer(0.25, holder.close)
        release.start()
        try:
            result = self.bind()
        finally:
            release.join()
            if not holder.closed:
                holder.close()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = list(self.root.glob('*.json'))
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0].read_text())['pr'], 42)


if __name__ == '__main__':
    unittest.main()
