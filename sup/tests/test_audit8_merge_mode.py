"""Loss of activated enforcement is distinct from the owner-authorized staged default."""
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(SUP))
from merge_independent import completion_enforced


class ActivationHistory(unittest.TestCase):
    def test_a1_9_lost_activated_mode_refuses_but_never_activated_default_stays_staged(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d); mode = state / 'enforce-merge-record'
            with self.assertRaisesRegex(ValueError,'declaration'):completion_enforced(state)
            mode.write_text('enforce\n')
            self.assertTrue(completion_enforced(state))
            mode.unlink()
            with self.assertRaisesRegex(ValueError, 'lost.*activated'):
                completion_enforced(state)
            mode.write_text('staged\n')
            with self.assertRaisesRegex(ValueError,'downgrade'):completion_enforced(state)
            mode.write_text('enforce\n'); self.assertTrue(completion_enforced(state))
            mode.unlink()
            with self.assertRaises(ValueError): completion_enforced(state)
