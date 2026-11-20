"""Bounded descriptor capture regressions using real temporary files."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from worker_execution import store


class StoreBounds(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_scan_uses_call_time_caps(self):
        (self.root/'member').write_bytes(b'12345')
        previous = store.MAX_FILE_BYTES
        try:
            store.MAX_FILE_BYTES = 4
            with self.assertRaisesRegex(ValueError, 'exceeds per-file cap'):
                store.scan(self.root)
        finally:
            store.MAX_FILE_BYTES = previous

    def test_regular_debits_shared_aggregate_budget_only_after_success(self):
        first = self.root/'first';first.write_bytes(b'1234')
        second = self.root/'second';second.write_bytes(b'567')
        budget = store.CaptureBudget(6)
        self.assertEqual(store.regular(first, budget)[0], b'1234')
        self.assertEqual(budget.remaining, 2)
        with self.assertRaisesRegex(ValueError, 'exceeds aggregate cap'):
            store.regular(second, budget)
        self.assertEqual(budget.remaining, 2)

    @unittest.skipUnless(Path('/proc/self/maps').exists(), 'requires Linux procfs')
    def test_proc_regular_file_over_cap(self):
        previous = store.MAX_FILE_BYTES
        try:
            store.MAX_FILE_BYTES = 16
            with self.assertRaisesRegex(ValueError, 'exceeds per-file cap'):
                store.regular(Path('/proc/self/maps'))
        finally:
            store.MAX_FILE_BYTES = previous

    def test_exact_limits_succeed(self):
        path = self.root/'exact';path.write_bytes(b'exact')
        previous = store.MAX_FILE_BYTES
        try:
            store.MAX_FILE_BYTES = 5
            budget = store.CaptureBudget(5)
            self.assertEqual(store.regular(path, budget)[0], b'exact')
            self.assertEqual(budget.remaining, 0)
        finally:
            store.MAX_FILE_BYTES = previous

    def test_empty_inventory_uses_zero_aggregate_budget(self):
        rows, contents = store.scan(self.root)
        self.assertEqual(rows, {})
        self.assertEqual(contents, {})


if __name__ == '__main__':
    unittest.main()
