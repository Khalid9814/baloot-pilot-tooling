"""Canonical admission survives the tooling-pilot stage boundaries."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sup.tests import test_tooling_library_admission as existing

pilot = existing.pilot
admission = pilot._admission


class AdmissionRoundTrip(unittest.TestCase):
    def setUp(self):
        self.helper = existing.LibraryAdmission()
        prefix = 'Maximum | json | '
        suffix = ' | docs | a.py'
        self.rows = [
            'URLs | urllib.parse | https://github.com/org/repo | docs | a.py',
            'Mentions | markdown_it | @owner | docs | a.py',
            'Numbers | json | issue #123 and gh-456 | docs | a.py',
            prefix + 'x' * (300 - len(prefix) - len(suffix)) + suffix,
        ]
        self.assertEqual(len(self.rows[-1]), 300)
        self.body = (
            '## Summary\nWriter quote:\n```text\n## LIBRARY_ADMISSION\n```\n'
        )

    def test_neutralized_over_limit_row_refuses_at_planning(self):
        prefix = 'Need | json | '
        suffix = ' github.com | docs | a.py'
        row = prefix + 'x' * (300 - len(prefix) - len(suffix)) + suffix
        self.assertEqual(len(row), 300)
        with self.assertRaisesRegex(ValueError, '^plan library admission malformed$'):
            admission.validate_admission([row])

    def test_saved_plan_round_trips_every_stage_and_ignores_quoted_heading(self):
        canonical = admission.canonical_admission(self.rows)
        self.assertEqual(len(canonical[-1]), 300)
        self.assertEqual(admission.validate_admission(canonical), canonical)
        self.assertEqual(admission.canonical_admission(canonical), canonical)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            body = root / 'body.md'
            plan = root / 'plan.json'
            body.write_text(self.body, encoding='utf-8')
            normalized = pilot.normalize(self.helper.plan(self.rows), ['a.py'])
            plan.write_text(json.dumps(normalized), encoding='utf-8')
            prompt = self.helper.action('prompt', plan)
            self.assertTrue(all(row in prompt for row in canonical))
            with mock.patch.object(admission.subprocess, 'run') as run:
                self.assertEqual(self.helper.action('label', plan, 'owner/repo'), '')
            run.assert_not_called()
            self.assertFalse(admission._has_admission_section(self.body))
            rendered = self.helper.action('body', body, plan)
            self.assertTrue(all(row in rendered for row in canonical))
            env = {'REPO': 'owner/repo', 'BRANCH': 'pilot/issue-1',
                   'TITLE': 'Example', 'ISSUE': '1'}
            result = subprocess.CompletedProcess([], 0, stdout='created\n')
            with mock.patch.dict(os.environ, env), mock.patch.object(
                    admission.subprocess, 'run', return_value=result):
                self.helper.action('publish', body, plan)
            published = body.with_name('pr-body.final.md').read_text(encoding='utf-8')
            self.assertTrue(admission._has_admission_section(published))
            self.assertTrue(all(row in published for row in canonical))
            admission.validate_repair_body(published, canonical)
            repair = root / 'repair.md'
            repair.write_text(published, encoding='utf-8')
            repaired = self.helper.action('repair', repair, plan)
            self.assertTrue(all(row in repaired for row in canonical))
            section = admission._render_admission_section(canonical)
            cases = [
                ('backtick fence', self.body + '```python\ncode\n'),
                ('tilde fence', self.body + '~~~python\ncode\n'),
                ('div block', self.body + '<div>\ncontent'),
                ('comment block', self.body + '<!-- open\ncontent'),
                ('equal section', self.body + section),
                ('different section', self.body + admission._render_admission_section(
                    ['Other | json | json.loads | docs | a.py'])),
            ]
            for name, original in cases:
                with self.subTest(composition=name):
                    body.write_text(original, encoding='utf-8')
                    if name == 'different section':
                        with self.assertRaisesRegex(ValueError, 'PR library admission missing'):
                            self.helper.action('body', body, plan)
                        with mock.patch.dict(os.environ, env), mock.patch.object(
                                admission.subprocess, 'run'):
                            with self.assertRaises(ValueError):
                                self.helper.action('publish', body, plan)
                        continue
                    rendered = self.helper.action('body', body, plan)
                    self.assertEqual(admission._admission_rows(rendered), canonical)
                    with mock.patch.dict(os.environ, env), mock.patch.object(
                            admission.subprocess, 'run', return_value=result):
                        self.helper.action('publish', body, plan)
                    published = body.with_name('pr-body.final.md').read_text(encoding='utf-8')
                    self.assertEqual(admission._admission_rows(published), canonical)


if __name__ == '__main__':
    unittest.main()
