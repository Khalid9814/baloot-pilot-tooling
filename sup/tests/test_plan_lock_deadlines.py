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

    def test_nested_operations_do_not_consume_outer_transaction_budget(self):
        locks = Locks(self.root / 'nested', int(time.time()), [], lambda _: 'OPEN',
                      lambda _: True, acquisition_budget=0.2)
        with locks.transaction():
            time.sleep(0.5)
            with locks.transaction():
                pass
            self.assertEqual(locks.records(), [])
            self.assertEqual(locks.recover(), [])
            created = locks.acquire('nested-slice', ['nested.py'])
            self.assertEqual(len(created), 1)
            self.assertEqual(len(locks.records()), 1)

    def test_refusal_resets_depth_and_lock_can_be_reacquired(self):
        locks = Locks(self.root / 'refusal', int(time.time()), [], lambda _: 'OPEN',
                      lambda _: True, acquisition_budget=0.2)
        lock_path = locks.root / '.choose.lock'
        lock_path.parent.mkdir(parents=True)
        with lock_path.open('a') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, 'publication lock acquisition timed out'):
                with locks.transaction():
                    self.fail('contended transaction unexpectedly acquired the lock')
            self.assertEqual(locks._depth, 0)
        with locks.transaction():
            self.assertEqual(locks._depth, 1)
        self.assertEqual(locks._depth, 0)

    def test_contended_refusal_backs_off_instead_of_busy_spinning(self):
        locks = Locks(self.root / 'backoff', int(time.time()), [], lambda _: 'OPEN',
                      lambda _: True, acquisition_budget=0.3)
        lock_path = locks.root / '.choose.lock'
        lock_path.parent.mkdir(parents=True)
        with lock_path.open('a') as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            wall_started = time.monotonic()
            cpu_started = time.process_time()
            with self.assertRaisesRegex(ValueError, 'publication lock acquisition timed out'):
                with locks.transaction():
                    self.fail('contended transaction unexpectedly acquired the lock')
            cpu_elapsed = time.process_time() - cpu_started
            wall_elapsed = time.monotonic() - wall_started
        self.assertGreaterEqual(wall_elapsed, 0.25)
        self.assertLess(cpu_elapsed, wall_elapsed * 0.25)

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
