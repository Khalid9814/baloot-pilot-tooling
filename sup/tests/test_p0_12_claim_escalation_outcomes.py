import json
import sys
import tempfile
import unittest
from pathlib import Path

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from claim_outcomes import identity, pending, record


class ClaimOutcomeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.state = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_claim_failure_classes_remain_distinct(self):
        classes = ("busy-lease", "stopped-incident", "capacity", "observation-failure")
        for result in classes:
            row = record(self.state, 41, "claim", "incident-a", outcome=result,
                         delivery="pending", stderr="ssh refused" if result == classes[-1] else "")
            self.assertEqual(row["outcome"], result, f"expected {result}")
            self.assertEqual(row["stderr"], "ssh refused" if result == classes[-1] else "")

    def test_same_incident_retries_one_pending_alert(self):
        first = record(self.state, 41, "wake", "incident-a", outcome="observation-failure",
                       delivery="pending")
        second = record(self.state, 41, "wake", "incident-a", delivery="pending")
        self.assertEqual(first["identity"], second["identity"])
        self.assertEqual(len(pending(self.state)), 1)

    def test_release_failure_is_not_reported_as_success(self):
        row = record(self.state, 41, "release", "generation-a", outcome="observation-failure",
                     delivery="pending", stderr="ssh lost")
        self.assertEqual(row["delivery"], "pending")
        self.assertEqual(row["stderr"], "ssh lost")

    def test_mirror_failure_keeps_one_durable_pending_alert(self):
        record(self.state, 41, "mirror", "incident-a", outcome="observation-failure",
               delivery="pending", stderr="mirror failed")
        retry = record(self.state, 41, "mirror", "incident-a", delivery="pending")
        self.assertEqual(retry["delivery"], "pending")
        self.assertEqual(len(pending(self.state)), 1)

    def test_lost_wake_response_remains_pending_until_reconcile(self):
        record(self.state, 41, "wake", "incident-a", outcome="observation-failure",
               delivery="pending", stderr="lost response")
        self.assertEqual(len(pending(self.state)), 1)
        record(self.state, 41, "wake", "incident-a", delivery="delivered")
        self.assertEqual(pending(self.state), [])

    def test_unhold_error_is_retained_and_retried(self):
        failed = record(self.state, 41, "unhold", "incident-a", outcome="observation-failure",
                        delivery="pending", stderr="permission denied")
        retried = record(self.state, 41, "unhold", "incident-a", delivery="reconciled")
        self.assertEqual(failed["stderr"], "permission denied")
        self.assertEqual(retried["delivery"], "reconciled")
        self.assertEqual(pending(self.state), [])

    def test_identity_binds_pr_operation_and_incident(self):
        base = identity(41, "claim", "incident-a")
        self.assertNotEqual(base, identity(42, "claim", "incident-a"))
        self.assertNotEqual(base, identity(41, "release", "incident-a"))
        self.assertNotEqual(base, identity(41, "claim", "incident-b"))

    def test_stopped_or_observation_failure_is_not_logged_as_claimed_by_another_slot(self):
        source = (SUP / "prep" / "select-work.sh").read_text()
        self.assertNotIn("is claimed by another slot/host", source)
        self.assertIn("stopped incident requires owner disposition", source)
        self.assertIn("claim observation failed", source)


if __name__ == "__main__":
    unittest.main()
