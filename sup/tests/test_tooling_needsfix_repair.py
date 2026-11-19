"""Focused repair-mode refusal contract checks."""
import json
import unittest

from sup.tests.test_tooling_needsfix_flow import NeedsFixIntake


class NeedsFixRepair(NeedsFixIntake):
    def test_repair_refuses_before_plan_without_consuming_round(self):
        result = self.run_intake()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assert_no_work_mutations()
        self.assertFalse((self.state / f'fixcount-{self.pr}').exists())
        events = [json.loads(line) for line in
                  (self.state / f'fixrounds-{self.pr}.jsonl').read_text().splitlines()]
        self.assertEqual([row['kind'] for row in events], ['intake'])
        self.assertIn(f'needs-fix repair refused for PR #{self.pr}', self.log.read_text())
