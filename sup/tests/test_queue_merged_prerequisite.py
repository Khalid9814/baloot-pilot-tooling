"""GATE-MERGED authorizes only a positively merged prerequisite (F01)."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from queue_readiness import evaluate


class MergedPrerequisite(unittest.TestCase):
    def decision(self, states, gates='7'):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = root / 'task.md'
            packet.write_text('TASK_CODE: F01\nEXPECTED_FILES: src/a.py\nGATE-MERGED: '+gates+'\n')
            return evaluate(packet, root, dict(open_prs=[], pr_states=states,
                                              receipt=True, verifier=True, overlap=True))

    def test_closed_without_merge_does_not_satisfy_prerequisite(self):
        result = self.decision({'7': 'CLOSED'})
        self.assertFalse(result['ready'])
        self.assertIn('waiting PR 7', result['reasons'])

    def test_positive_merge_satisfies_prerequisite(self):
        self.assertTrue(self.decision({'7': 'MERGED'})['ready'])

    def test_open_unknown_missing_or_malformed_state_cannot_admit(self):
        for value in ('OPEN', 'UNKNOWN', '', None, False, 'merged', 'CLOSED'):
            with self.subTest(value=value):
                self.assertFalse(self.decision({'7': value})['ready'])
        self.assertFalse(self.decision({})['ready'])

    def test_every_dependency_must_be_merged(self):
        result = self.decision({'7': 'MERGED', '8': 'CLOSED'}, '7 8')
        self.assertFalse(result['ready'])
        self.assertEqual(result['reasons'], ['waiting PR 8'])
        self.assertTrue(self.decision({'7': 'MERGED', '8': 'MERGED'}, '7 8')['ready'])

    def test_invalid_pr_number_never_admits_even_with_merged_fact(self):
        self.assertFalse(self.decision({'not-a-pr': 'MERGED'}, 'not-a-pr')['ready'])


if __name__ == '__main__':
    unittest.main()
