"""Private origin parsing and provider fallback stay narrow and fail closed."""
from pathlib import Path
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))


class ConsumerGateTests(unittest.TestCase):
    def test_row_origin_preserves_legacy_and_explicit_origins(self):
        import owner_channel
        prefix = ['1', '1-1', '0' * 64, '1' * 64, '{}']
        self.assertEqual(owner_channel._row_origin(prefix), 'legacy')
        self.assertEqual(owner_channel._row_origin(prefix + ['central']), 'central')
        self.assertEqual(owner_channel._row_origin(prefix + ['worker']), 'worker')

    def test_row_origin_refuses_bad_width_or_value(self):
        import owner_channel
        prefix = ['1', '1-1', '0' * 64, '1' * 64, '{}']
        for row in (prefix[:4], prefix + ['central', 'extra'], prefix + ['host']):
            with self.subTest(row=row):
                with self.assertRaisesRegex(ValueError, '^invalid owner chain row$'):
                    owner_channel._row_origin(row)

    def test_worker_decision_does_not_probe_host_or_filesystem_origin(self):
        import owner_channel
        self.assertNotIn('BALOOT_HOST', Path(owner_channel.__file__).read_text())
        self.assertNotIn('worker_publication = any', Path(owner_channel.__file__).read_text())


if __name__ == '__main__':
    unittest.main()
