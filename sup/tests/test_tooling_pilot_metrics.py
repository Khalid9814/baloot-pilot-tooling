"""Pilot metrics: changed_lines includes deletions; added_lines counts additions only."""
import json
import shutil
import unittest
from pathlib import Path

from sup.tests import test_tooling_pilot as tooling_pilot


class ToolingPilotMetrics(unittest.TestCase):
    def setUp(self):
        tooling_pilot.ToolingPilot.setUp(self)
        self.env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='')
        bins = Path(self.env['PATH'].split(':')[0])
        self.add_fixture(bins / 'gh', 'if [ "$TEST_SETUP_FAILURE" = yes ] && [[ " $* " == *"--json title,body"* ]]; then exit 1; fi\n')
        self.add_fixture(bins / 'git', 'if [[ " $* " == *" push "* ]]; then echo "git push $*" >> "$TEST_CALLS"; [ "$TEST_PUSH_FAILURE" != yes ] || exit 1; exit 0; fi\n')
        timeout = bins / 'timeout'
        timeout.write_text('#!/bin/bash\nif [ "$TEST_IMPLEMENTATION_FAILURE" = yes ] && [[ " $* " == *" workspace-write "* ]]; then exit 7; fi\nexec "$REAL_TIMEOUT" "$@"\n')
        timeout.chmod(0o755)
        self.env['REAL_TIMEOUT'] = shutil.which('timeout')

    @staticmethod
    def add_fixture(path, fixture):
        text = path.read_text()
        path.write_text(text.replace('#!/bin/bash\n', '#!/bin/bash\n' + fixture, 1))

    def run_slot(self, **extra):
        return tooling_pilot.ToolingPilot.run_slot(self, **extra)

    def run_change(self, body, action, **extra):
        return tooling_pilot.ToolingPilot.run_change(self, body, action, **extra)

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
        self.assertTrue(any('--add-label pilot:prepared' in c for c in tooling_pilot.ToolingPilot.calls_made(self)))
        self.assertIn('prepared: https://example.invalid/pr/7', self.log.read_text())

    def test_plan_failure_reason_is_pinned(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_VALIDATOR_FAILURE='fixture-secret')
        self.assertEqual(result.returncode, 1, result.stderr)
        row, = self.results()
        self.assertEqual((row['outcome'], row['reason']), ('failure', 'plan_failed'))
        self.assertIs(type(row['elapsed_seconds']), int)
        self.assertNotIn('pr_url', row)
        self.assertNotIn('fixture-secret', json.dumps(row))
        calls = tooling_pilot.ToolingPilot.calls_made(self)
        self.assertTrue(any('--add-label pilot:failed' in c for c in calls))
        self.assertTrue(any(c.startswith('gh issue comment') and 'could not prepare' in c for c in calls))
        self.assertIn('issue #7 failed:', self.log.read_text())

    def test_setup_failure_reason_is_pinned(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_SETUP_FAILURE='yes')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'task_setup_failed')

    def test_implementation_failure_reason_is_pinned(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_IMPLEMENTATION_FAILURE='yes')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'implementation_failed')

    def test_gate_failure_reason_is_pinned(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'binary')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'gate_failed')

    def test_publish_failure_reason_is_pinned(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed', TEST_PUSH_FAILURE='yes')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'publish_failed')

    def test_extra_gate_failure_has_pinned_reason(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'extra')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(self.results()[0]['reason'], 'touched a file outside the allowed list')

    def test_counts_use_checked_diff_not_zero(self):
        result = self.run_change('## Allowed files\n- `a.txt`\n', 'allowed')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        self.assertEqual((self.results()[0]['changed_lines'], self.results()[0]['file_count']), (1, 1))
        self.assertEqual(self.results()[0]['added_lines'], 1)

    def test_rename_counts_deletion_and_addition_paths(self):
        result = self.run_change('## Allowed files\n- `a2.txt`\n- `b.txt`\n', 'rename')
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        row, = self.results()
        self.assertEqual((row['file_count'], row['changed_lines']), (2, 2))
        self.assertEqual(row['added_lines'], 1)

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
            result = tooling_pilot.ToolingPilot.run_slot(helper, TEST_ISSUE='7')
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse((helper.state / 'task-results').exists())
        finally:
            helper.doCleanups()


if __name__ == '__main__':
    unittest.main()
