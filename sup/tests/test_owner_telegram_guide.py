"""Keep the operator guide aligned with landed owner Telegram behavior."""
from pathlib import Path
import re
import unittest

SUP = Path(__file__).resolve().parents[1]
GUIDE = SUP / 'owner-telegram.md'


class OwnerTelegramGuide(unittest.TestCase):
    def test_no_stale_open_markers(self):
        text = GUIDE.read_text()
        for marker in ('A3-06 remains open', 'A3-08 remains open'):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, text)

    def test_cited_sup_paths_exist(self):
        text = GUIDE.read_text()
        cited = re.findall(r'`(sup/[^`]+)`', text)
        missing = [path for path in cited if not (SUP.parent / path).exists()]
        self.assertEqual(missing, [])

    def test_stalled_alert_documented(self):
        self.assertIn('sup/watchdog_parts/owner_operations.py', GUIDE.read_text())
