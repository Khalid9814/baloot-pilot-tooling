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
            # audit11 b4-ledger G022: draft static review and post-Ready execution
            # have separate evidence requirements; both still forbid lane skips.
            self.assertRegex(step, r'0 skipped|zero skipped|zero-skipped')
        self.assertIn('required database lane', blocking)
        self.assertIn('stage-specific evidence rule in 5b', blocking)
        self.assertIn('Before Ready, review database-lane wiring and static safety', static)
        self.assertIn('the lane provides its disposable database and opt-in', static)
        self.assertIn('selects every affected suite', static)
        self.assertIn('requires zero skipped tests', static)
        self.assertIn('assertions use only rows the test created', static)
        self.assertIn('missing Ready-only execution logs are a merge prerequisite', static)
        self.assertIn('After Ready', static)
        self.assertIn('exact final head', static)
        self.assertIn('Never run real PostgreSQL suites', static)


if __name__ == '__main__': unittest.main()
