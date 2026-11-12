"""Documentation contract: no contradictory instruction to cloud reviewers."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DatabaseLanePolicy(unittest.TestCase):
    def test_G111_database_skip_guidance_is_lane_specific_in_both_steps(self):
        lines = (ROOT/'autoreview/cloud/system.md').read_text().splitlines()
        static = next(line for line in lines if line.startswith('5b.'))
        blocking = next(line for line in lines if line.startswith('6. '))
        self.assertNotIn('no env-gated skip', static)
        for step in (static, blocking):
            self.assertIn('non-database lanes', step)
            self.assertIn('0 skipped', step)
            self.assertIn('required database lane', step)
        self.assertIn('Never run real PostgreSQL suites', static)


if __name__ == '__main__': unittest.main()
