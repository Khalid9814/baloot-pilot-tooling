"""Restored prep history proof inputs stay byte-exact (P0-12a)."""
# LIBRARY_ADMISSION: history digests | hashlib@Python 3.12 | hashlib.sha256 |
#   Python 3.12 Library Reference hashlib, checked 2026-11-25 | sup/tests/test_p0_12a_prep_history.py
# LIBRARY_ADMISSION: revision rows | json@Python 3.12 | json.loads |
#   Python 3.12 Library Reference json, checked 2026-11-25 | sup/tests/test_p0_12a_prep_history.py
# LIBRARY_ADMISSION: repository paths | pathlib@Python 3.12 | pathlib.Path |
#   Python 3.12 Library Reference pathlib, checked 2026-11-25 | sup/tests/test_p0_12a_prep_history.py
import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASELINES = {
    "sup/prep/wake-supervisor.sh": (
        "sup/prep/history/wake-supervisor.sh.before",
        "037819ebbf0ef2f2804e4d103c37a8d88bf6505be92140bd7d57786398cc3ab2",
    ),
    "sup/prep/recover-publication.sh": (
        "sup/prep/history/recover-publication.sh.before",
        "6e47e9c3898db221fc85de9d91b1df193a23335adb89287f156ee32eb2380a03",
    ),
}


class PrepHistoryBaselines(unittest.TestCase):
    def test_history_bytes_match_certified_baselines(self):
        for module, (history, expected) in BASELINES.items():
            with self.subTest(module=module):
                content = (ROOT / history).read_bytes()
                self.assertEqual(hashlib.sha256(content).hexdigest(), expected)

    def test_baseline_rows_match_history_bytes(self):
        record = json.loads(
            (ROOT / "sup/prep/behavior-revisions.json").read_text()
        )
        rows = {row["path"]: row for row in record["behavior_revisions"]}
        for module, (history, expected) in BASELINES.items():
            with self.subTest(module=module):
                row = rows[module]
                self.assertEqual(row["historical_path"], history)
                self.assertEqual(row["historical_sha256"], expected)
                current = (ROOT / module).read_bytes()
                self.assertEqual(row["current_sha256"], hashlib.sha256(current).hexdigest())


if __name__ == "__main__":
    unittest.main()
