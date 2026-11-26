import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sup"))

from sup.state_generation import snapshot


class ClaimOutcomeStateGenerationTests(unittest.TestCase):
    def test_state_generation_snapshot_excludes_claim_outcome_database(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary) / "baloot-state"
            state.mkdir()
            names = (
                "claim-outcomes.sqlite3",
                "claim-outcomes.sqlite3-journal",
                "claim-outcomes.sqlite3-wal",
                "claim-outcomes.sqlite3-shm",
            )
            for name in names:
                (state / name).write_bytes(b"private database")
            (state / "wake-receipts").mkdir()
            (state / "wake-receipts" / "receipt.json").write_text("{}")
            result = snapshot(state)
            self.assertFalse(set(result["files"]) & {
                *names,
                "wake-receipts/receipt.json",
            })


if __name__ == "__main__":
    unittest.main()
