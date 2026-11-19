"""Machine-readable results for normal tooling-pilot task runs."""
import json
import unittest
from pathlib import Path

from sup.tests.test_tooling_pilot import ToolingPilot


class ToolingPilotMetrics(unittest.TestCase):
    def setUp(self):
        ToolingPilot.setUp(self)
        self.env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='')

    def run_slot(self, **extra):
        return ToolingPilot.run_slot(self, **extra)

    def run_change(self, body, action, **extra):
        return ToolingPilot.run_change(self, body, action, **extra)

    def results(self):
        directory = self.state / 'task-results'
        return [json.loads(p.read_text()) for p in directory.glob('*.json')] if directory.is_dir() else []

    def test_success_writes_one_complete_result(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        rows = self.results()
        self.assertEqual(len(rows), 1)
        self.assertIs(type(rows[0]['elapsed_seconds']), int)
        self.assertEqual((rows[0]['changed_lines'], rows[0]['file_count']), (1, 1))
        self.assertEqual((rows[0]['outcome'], rows[0]['pr_url']), ('success', 'https://example.invalid/pr/7'))
        self.assertTrue(any('--add-label pilot:prepared' in c for c in ToolingPilot.calls_made(self)))
        self.assertIn('prepared: https://example.invalid/pr/7', self.log.read_text())

    def test_failure_writes_elapsed_and_stable_reason(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_VALIDATOR_FAILURE='fixture-secret')
        self.assertEqual(result.returncode, 1, result.stderr)
        row, = self.results()
        self.assertEqual((row['outcome'], row['reason']), ('failure', 'plan_failed'))
        self.assertIs(type(row['elapsed_seconds']), int)
        self.assertNotIn('pr_url', row)
        self.assertNotIn('fixture-secret', json.dumps(row))
        calls = ToolingPilot.calls_made(self)
        self.assertTrue(any('--add-label pilot:failed' in c for c in calls))
        self.assertTrue(any(c.startswith('gh issue comment') and 'could not prepare' in c for c in calls))
        self.assertIn('issue #7 failed:', self.log.read_text())

    def test_extra_gate_failure_has_pinned_reason(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'extra')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'touched a file outside the allowed list')

    def test_counts_use_checked_diff_not_zero(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertEqual((self.results()[0]['changed_lines'], self.results()[0]['file_count']), (1, 1))

    def test_rename_counts_deletion_and_addition_paths(self):
        result = self.run_change('## Allowed files\n- `a2.txt`\n- `b.txt`\n', 'rename')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        row, = self.results()
        self.assertEqual((row['file_count'], row['changed_lines']), (2, 2))

    def test_result_write_error_does_not_change_task_outcome(self):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / 'task-results').write_text('blocked')
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertIn('task result write failed', self.log.read_text())

    def test_repair_path_writes_no_result(self):
        from sup.tests.test_tooling_needsfix_flow import NeedsFixIntake
        helper = NeedsFixIntake()
        helper.setUp()
        try:
            helper.env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='')
            result = ToolingPilot.run_slot(helper, TEST_ISSUE='7')
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse((helper.state / 'task-results').exists())
        finally:
            helper.doCleanups()


if __name__ == '__main__':
    unittest.main()
