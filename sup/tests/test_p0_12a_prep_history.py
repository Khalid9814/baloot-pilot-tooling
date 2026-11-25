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
                self.assertEqual(content, (ROOT / module).read_bytes())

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
                self.assertEqual(row["current_sha256"], expected)


if __name__ == "__main__":
    unittest.main()
