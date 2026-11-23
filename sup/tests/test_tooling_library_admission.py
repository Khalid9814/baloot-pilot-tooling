"""Library admission validation and publication helper contracts."""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sup.tests import test_tooling_pilot

MODULE = Path(__file__).resolve().parents[1] / 'engine' / 'tooling_pilot.py'
spec = importlib.util.spec_from_file_location('tooling_admission', MODULE)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


class LibraryAdmission(unittest.TestCase):
    allowed = ['a.py']
    standard = (
        'Plan | json | json.loads | Python 3.12.16 Library Reference, json, '
        'checked 2026-11-23 | a.py'
    )
    package = (
        'Render | markdown-it-py@3.0.0 | MarkdownIt | API docs, 3.0.0, '
        'checked 2026-11-23 | a.py'
    )
    exception = (
        'exception | need | candidates do not cover need | cited spec | '
        'edge and bypass tests'
    )

    def plan(self, rows=None):
        return {
            'files': ['a.py'],
            'approach': 'reuse',
            'reuse': 'stdlib',
            'tests': ['test'],
            'library_admission': rows if rows is not None else [self.standard],
        }

    def boundary_rows(self):
        prefix = 'Need | json | '
        suffix = ' | docs | a.py'
        row = prefix + ('x' * (294 - len(prefix) - len(suffix))) + suffix
        return [row] * 34

    def write_json(self, path, value):
        path.write_text(json.dumps(value), encoding='utf-8')

    def action(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            pilot.admission_action(['tooling_pilot.py', 'admission', *map(str, args)])
        return output.getvalue()

    def run_slot(self, value, **extra):
        slot = test_tooling_pilot.ToolingPilot()
        slot.setUp()
        self.addCleanup(slot.doCleanups)
        result = slot.run_slot(
            TEST_ISSUE='7',
            TEST_ISSUE_BODY='## Allowed files\n- `a.txt`\n',
            TEST_PLAN=json.dumps(value),
            TEST_ACTION='allowed',
            **extra,
        )
        return slot, result

    def test_valid_stdlib_packages_exception_and_none(self):
        package_rows = [
            f'Render | {name}@{version} | API | docs, {version}, checked date | a.py'
            for name, version in pilot.admitted_libraries().items()
        ]
        rows_to_check = [[self.standard],
            *([f'Render | {name} | API | docs | a.py'] for name in (
                'urllib.parse', 'concurrent.futures', 'os.path',
                'xml.etree.ElementTree', 'email.mime.text', 'markdown_it', 'jsonschema')),
            *([row] for row in package_rows),
            ['Render | markdown-it-py@3.0.0 | API | docs | a.py'],
            [self.exception],
            ['none | no generic logic is added'],
        ]
        for rows in rows_to_check:
            with self.subTest(rows=rows):
                result = pilot.normalize(self.plan(rows), self.allowed)
                self.assertEqual(result['library_admission'], rows)

    def test_plan_without_library_admission_refuses_before_writer(self):
        value = self.plan()
        del value['library_admission']
        value['files'] = ['a.txt']
        slot, result = self.run_slot(value)
        self.assertEqual(result.returncode, 1)
        self.assertIn('plan library admission missing', slot.log.read_text())
        calls = slot.calls_made()
        self.assertEqual(sum(line.startswith('codex ') for line in calls), 1)
        self.assertFalse(any('workspace-write' in line for line in calls))
        self.assertFalse(any(line.startswith('git push ') for line in calls))
        self.assertFalse(any(line.startswith('gh pr create ') for line in calls))

    def test_malformed_admission_rows_refuse(self):
        malformed = [
            [],
            ['x | y'],
            ['Plan | json || doc | file'],
            ['none | reason', self.standard],
            ['none | first', 'none | second'],
            *(['none | ' + spaces] for spaces in ('', '  ')),
            ['x\ny | z | api | docs | file'],
            ['x\x01y | z | api | docs | file'],
            ['x\x85y | z | api | docs | file'],
            ['x | y | z | `f` | q'],
        ]
        for rows in malformed:
            with self.subTest(rows=rows), self.assertRaisesRegex(
                    ValueError, '^plan library admission malformed$'):
                pilot.normalize(self.plan(rows), self.allowed)

    def test_unknown_or_wrong_version_library_refuses(self):
        providers = ('made-up@1.0', 'jsonschema@4.10.2', 'notadmitted',
                     'notastdlib.mod', 'Markdown_it', 'markdown it', 'markdown_it .parse')
        for provider in providers:
            row = f'Need | {provider} | api | docs | a.py'
            with self.subTest(provider=provider):
                with self.assertRaises(ValueError) as caught:
                    pilot.normalize(self.plan([row]), self.allowed)
                lines = str(caught.exception).splitlines()
                self.assertEqual(lines[0], 'plan library not admitted')
                self.assertEqual(
                    lines[1],
                    f'DEPENDENCY_REQUEST: {provider} | Need | missing from admitted lock',
                )

    def test_failure_comment_contains_dependency_request(self):
        row = 'Need | unknown-pkg@9.0 | api | docs | a.txt'
        value = self.plan([row])
        value['files'] = ['a.txt']
        slot, result = self.run_slot(value)
        self.assertEqual(result.returncode, 1)
        calls = slot.calls_made()
        comments = [line for line in calls if 'Pilot could not prepare this issue:' in line]
        self.assertTrue(comments)
        self.assertIn(
            'plan refused: plan library not admitted DEPENDENCY_REQUEST:',
            comments[-1],
        )
        self.assertIn('unknown-pkg@9.0 | Need | missing from admitted lock', comments[-1])
        self.assertFalse(any('workspace-write' in line for line in calls))
        self.assertFalse(any(line.startswith('git push ') for line in calls))
        self.assertFalse(any(line.startswith('gh pr create ') for line in calls))

    def test_dependency_request_comment_is_bounded_in_utf8(self):
        row = f'Need | {"🤖" * 115}@1 | api | docs | a.py'
        with tempfile.TemporaryDirectory() as temp:
            issue = Path(temp) / 'issue.md'
            raw = Path(temp) / 'plan.json'
            output = Path(temp) / 'normalized.json'
            issue.write_text('## Allowed files\n- `a.py`\n', encoding='utf-8')
            self.write_json(raw, self.plan([row]))
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors):
                result = pilot.main(['tooling_pilot.py', str(issue), str(raw), str(output)])
        lines = errors.getvalue().splitlines()
        self.assertEqual(result, 1)
        self.assertEqual(lines[0], 'plan library not admitted')
        self.assertTrue(lines[1].startswith('DEPENDENCY_REQUEST: '))
        self.assertLessEqual(len('\n'.join(lines).encode('utf-8')), 500)

    def test_admission_entry_bounds_and_preservation(self):
        prefix = 'Need | json | '
        suffix = ' | docs | a.py'
        raw = prefix + ('x' * (300 - len(prefix) - len(suffix))) + suffix
        normalized = pilot.validate_admission([raw])[0]
        self.assertEqual(len(normalized), 300)
        self.assertEqual(normalized, raw)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            body.write_text('Summary', encoding='utf-8')
            self.write_json(path, self.plan([raw]))
            self.assertIn(raw, self.action('body', body, path))
        unsafe_values = (
            'Need | json | Closes #123 | docs | a.py',
            'Need | json | @x | docs | a.py',
            'Need | json | https://github.com/org/repo | docs | a.py',
        )
        for value in unsafe_values:
            with self.subTest(value=value):
                result = pilot.validate_admission([value])[0]
                self.assertNotIn('Closes #123', result)
                self.assertNotIn('@x', result)
                self.assertNotIn('github.com', result)
        with self.assertRaisesRegex(
                ValueError, '^plan library admission malformed$'):
            pilot.validate_admission([raw + 'x'])

    def test_aggregate_limit_applies_in_normalizer_not_render(self):
        rows = []
        for index in range(34):
            prefix = f'Need {index} | json | '
            suffix = ' | docs | a.py'
            rows.append(prefix + ('x' * (300 - len(prefix) - len(suffix))) + suffix)
        self.assertEqual(max(map(len, rows)), 300)
        with self.assertRaisesRegex(
                ValueError, '^plan library admission malformed$'):
            pilot.normalize(self.plan(rows), self.allowed)

    def test_rendered_admission_boundary_refuses_before_writer(self):
        rows = self.boundary_rows()
        self.assertEqual(set(map(len, rows)), {294})
        value = self.plan(rows)
        value['files'] = ['a.txt']
        slot, result = self.run_slot(value)
        self.assertEqual(result.returncode, 1)
        self.assertIn('plan refused:', slot.log.read_text())
        calls = slot.calls_made()
        self.assertNotIn('workspace-write', '\n'.join(calls))
        self.assertFalse(any(line.startswith(('git push ', 'gh pr create ')) for line in calls))

    def test_largest_plan_accepted_admission_publishes(self):
        rows = self.boundary_rows()
        prefix = 'Need | json | '
        suffix = ' | docs | a.py'
        filler_size = 294 - len(prefix) - len(suffix)
        while len(pilot._admission._render_admission_section(rows)) > 10000:
            filler_size -= 1
            rows[0] = prefix + ('x' * filler_size) + suffix
        section = pilot._admission._render_admission_section(rows)
        self.assertEqual(len(section), 10000)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'pr-body.md'
            body.write_text('Summary\n', encoding='utf-8')
            self.write_json(path, self.plan(rows))
            completed = subprocess.CompletedProcess([], 0, stdout='https://example/pr/1\n')
            with mock.patch.dict(os.environ, {
                    'REPO': 'owner/repo', 'BRANCH': 'pilot/issue-1',
                    'TITLE': 'Example', 'ISSUE': '1'}):
                with mock.patch.object(
                        pilot._admission.subprocess, 'run', return_value=completed) as run:
                    self.action('publish', body, path)
            final_body = body.with_name('pr-body.final.md').read_text(encoding='utf-8')
            self.assertTrue(final_body.endswith(section))

    def test_admission_inventory_bootstrap_and_json_authoritative(self):
        self.assertEqual(pilot.admitted_libraries()['jsonschema'], '4.10.3')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'sup'
            (root / 'engine').mkdir(parents=True)
            (root / 'ci').mkdir()
            inventory = root / 'ci' / 'admitted-libraries.json'
            inventory.write_text('{"approved":"1.2"}', encoding='utf-8')
            original = pilot._admission.__file__
            try:
                pilot._admission.__file__ = str(root / 'engine' / 'tooling_admission.py')
                self.assertEqual(pilot.admitted_libraries(), {'approved': '1.2'})
            finally:
                pilot._admission.__file__ = original

    def test_render_excludes_admission_from_legacy_character_cap(self):
        rows = [f'Need {index} | json | api | docs | a.py' for index in range(50)]
        plan = self.plan(rows)
        self.assertLessEqual(len(pilot.render(plan)), pilot.MAX_RENDERED)

    def test_prompt_contains_frozen_admission_block(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            self.write_json(path, self.plan([self.standard]))
            prompt = self.action('prompt', path)
        self.assertIn('## Frozen LIBRARY_ADMISSION', prompt)
        self.assertIn(self.standard, prompt)
        self.assertIn('CPython 3.12.16 stdlib or an admitted library', prompt)
        self.assertIn('DEPENDENCY_REQUEST', prompt)
        shell = MODULE.with_name('tooling-pilot.sh').read_text(encoding='utf-8')
        self.assertIn('$(admission schema)', shell)
        self.assertIn('admission prompt "$RUN/plan.json"', shell)
        self.assertIn('> "$RUN/admission-prompt.txt"', shell)
        self.assertIn('|| task_fail "prompt failed"', shell)
        self.assertIn('$(cat "$RUN/admission-prompt.txt")', shell)
        guidance = MODULE.parents[2].joinpath('SUPERVISOR_CHECK.md').read_text()
        self.assertIn(
            'LIBRARY_ADMISSION_EXCEPTION: APPROVED | <exact entry> | <reviewed head sha>',
            guidance,
        )
        self.assertIn('Rejection or a missing receipt blocks merge approval', guidance)

    def test_prompt_marks_exception_for_non_author_review(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            self.write_json(path, self.plan([self.exception]))
            prompt = self.action('prompt', path)
        self.assertIn('non-author approval before merge', prompt)

    def test_exception_classification_accepts_spacing_and_case_variants(self):
        variants = (
            'exception|need|candidates do not cover need|cited spec|edge tests',
            'exception  |need|candidates do not cover need|cited spec|edge tests',
            'Exception|need|candidates do not cover need|cited spec|edge tests',
        )
        for row in variants:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'plan.json'
                body = Path(temp) / 'body.md'
                body.write_text('Summary', encoding='utf-8')
                self.write_json(path, self.plan([row]))
                prompt = self.action('prompt', path)
                publication = self.action('body', body, path)
                with mock.patch.object(
                        pilot._admission.subprocess, 'run',
                        return_value=subprocess.CompletedProcess([], 0)) as run:
                    label = self.action('label', path, 'owner/repo')
                self.assertIn('non-author approval before merge', prompt)
                self.assertIn('LIBRARY_ADMISSION_REVIEW: REQUIRED', publication)
                self.assertEqual(label.strip(), 'pilot:library-exception')
                run.assert_called_once()

    def test_pr_body_contains_frozen_rows_and_exception_marker_only_for_exception(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            body.write_text('## Summary\nReady\n', encoding='utf-8')
            self.write_json(path, self.plan([self.standard]))
            ordinary = self.action('body', body, path)
            self.assertIn('## LIBRARY_ADMISSION\n```text', ordinary)
            self.assertIn(self.standard, ordinary)
            self.assertNotIn('LIBRARY_ADMISSION_REVIEW: REQUIRED', ordinary)
            self.write_json(path, self.plan([self.exception]))
            exceptional = self.action('body', body, path)
        self.assertIn('LIBRARY_ADMISSION_REVIEW: REQUIRED', exceptional)

    def test_pr_body_neutralizes_closing_mentions_and_urls(self):
        raw = 'Need | json | Closes #123 @x https://github.com/a/b | docs | a.py'
        row = pilot.validate_admission([raw])[0]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            body.write_text('Summary', encoding='utf-8')
            self.write_json(path, self.plan([raw]))
            result = self.action('body', body, path)
        self.assertIn(row, result)
        self.assertNotIn('Closes #123', result)
        self.assertNotIn('@x', result)
        self.assertNotIn('github.com', result)

    def test_pr_body_changed_entry_refuses_before_create(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            body.write_text(
                '## LIBRARY_ADMISSION\n```text\nother row\n```\n',
                encoding='utf-8',
            )
            self.write_json(path, self.plan([self.standard]))
            with self.assertRaisesRegex(
                    ValueError, '^PR library admission missing$'):
                pilot.admission_action([
                    'tooling_pilot.py', 'admission', 'body', str(body), str(path)
                ])

    def test_pr_body_missing_entry_refuses_before_create(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            body.write_text('Summary', encoding='utf-8')
            self.write_json(path, self.plan([self.standard]))
            with mock.patch.object(pilot._admission, '_render_admission_section', return_value=''):
                with self.assertRaisesRegex(
                        ValueError, '^PR library admission missing$'):
                    pilot.admission_action([
                        'tooling_pilot.py', 'admission', 'body', str(body), str(path)
                    ])

    def test_repair_parses_text_fence_and_carries_exact_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'body.md'
            path.write_text(
                '## Summary\ntext\n\n## LIBRARY_ADMISSION\n```text\n'
                + self.standard + '\n```\n',
                encoding='utf-8',
            )
            output = self.action('repair', path)
        self.assertIn('Carried LIBRARY_ADMISSION entries:', output)
        self.assertIn(self.standard, output)

    def test_repair_requires_frozen_admission(self):
        with tempfile.TemporaryDirectory() as temp:
            body = Path(temp) / 'body.md'
            plan = Path(temp) / 'plan.json'
            body.write_text(
                '## LIBRARY_ADMISSION\n```text\n' + self.standard + '\n```\n',
                encoding='utf-8',
            )
            self.write_json(plan, self.plan([self.package]))
            with self.assertRaisesRegex(
                    ValueError, '^plan library admission malformed$'):
                pilot.admission_action([
                    'tooling_pilot.py', 'admission', 'repair', str(body), str(plan)
                ])

    def test_repair_requires_markdown_text_fence(self):
        with tempfile.TemporaryDirectory() as temp:
            body = Path(temp) / 'body.md'
            body.write_text(
                '## LIBRARY_ADMISSION\n' + self.standard + '\n', encoding='utf-8'
            )
            with self.assertRaisesRegex(
                    ValueError, '^plan library admission malformed$'):
                pilot.admission_action([
                    'tooling_pilot.py', 'admission', 'repair', str(body)
                ])

    def test_exception_marks_pr_for_non_author_review(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            self.write_json(path, self.plan([self.exception]))
            calls = []

            def run(args, **kwargs):
                calls.append(args)
                return subprocess.CompletedProcess(args, 0)

            with mock.patch.object(pilot._admission.subprocess, 'run', side_effect=run):
                label = self.action('label', path, 'owner/repo')
            self.assertEqual(label.strip(), 'pilot:library-exception')
            self.assertEqual(calls[0][1:4], ['label', 'create', 'pilot:library-exception'])
        shell = MODULE.with_name('tooling-pilot.sh').read_text(encoding='utf-8')
        self.assertIn('admission publish "$RUN/pr-body.md" "$RUN/plan.json"', shell)
        self.assertIn('LIB_LABEL=$(admission label "$RUN/plan.json" "$REPO")', shell)
        self.assertIn('admission repair-label "$REPAIR_PR" "$REPO"', shell)
        self.assertIn(
            'admission repair-request "$REPAIR_PR" "$REPO" "$RUN/repair-body.md"',
            shell,
        )

    def test_publish_carries_exception_marker_and_label(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'pr-body.md'
            body.write_text('Summary\n', encoding='utf-8')
            self.write_json(path, self.plan([self.exception]))
            completed = subprocess.CompletedProcess([], 0, stdout='https://example/pr/1\n')
            with mock.patch.dict(os.environ, {
                    'REPO': 'owner/repo', 'BRANCH': 'pilot/issue-1',
                    'TITLE': 'Example', 'ISSUE': '1', 'LIB_LABEL': 'pilot:library-exception'}):
                with mock.patch.object(
                        pilot._admission.subprocess, 'run', return_value=completed) as run:
                    result = self.action('publish', body, path)
            self.assertEqual(result.strip(), 'https://example/pr/1')
            self.assertEqual(run.call_args.args[0][-2:], ['--label', 'pilot:library-exception'])
            final_body = body.with_name('pr-body.final.md').read_text(encoding='utf-8')
            self.assertIn('LIBRARY_ADMISSION_REVIEW: REQUIRED', final_body)

    def test_existing_exception_label_is_found_with_supported_gh_command(self):
        with tempfile.TemporaryDirectory() as temp:
            bin_dir = Path(temp) / 'bin'
            bin_dir.mkdir()
            gh = bin_dir / 'gh'
            gh.write_text(
                '#!/usr/bin/env python3\n'
                'import sys\n'
                'args = sys.argv[1:]\n'
                'label = "pilot:library-exception"\n'
                'if args == ["label", "create", label, "-R", "owner/repo", "--color", "5319e7"]:\n'
                '    raise SystemExit(1)\n'
                'expected = ["label", "list", "-R", "owner/repo", "--search", label,\n'
                '            "--json", "name", "--jq", ".[].name", "--limit", "1000"]\n'
                'if args != expected:\n'
                '    print("unsupported gh command", file=sys.stderr)\n'
                '    raise SystemExit(2)\n'
                'print(label)\n', encoding='utf-8')
            gh.chmod(0o755)
            path = Path(temp) / 'plan.json'
            self.write_json(path, self.plan([self.exception]))
            with mock.patch.dict(os.environ, {'PATH': str(bin_dir) + os.pathsep + os.environ['PATH']}):
                label = self.action('label', path, 'owner/repo')
        self.assertEqual(label.strip(), 'pilot:library-exception')

    def test_unavailable_exception_label_refuses_near_match_and_failed_search(self):
        for case, search_output, search_rc in (
                ('near match', 'pilot:library-exception-old\n', 0),
                ('search failure', 'pilot:library-exception\n', 1)):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                bin_dir = Path(temp) / 'bin'
                bin_dir.mkdir()
                calls = Path(temp) / 'calls'
                gh = bin_dir / 'gh'
                gh.write_text(
                    '#!/usr/bin/env python3\n'
                    'import os, sys\n'
                    'args = sys.argv[1:]\n'
                    'with open(os.environ["GH_CALLS"], "a", encoding="utf-8") as f:\n'
                    '    f.write(" ".join(args) + "\\n")\n'
                    'if args[:3] == ["label", "create", "pilot:library-exception"]:\n'
                    '    raise SystemExit(1)\n'
                    'if args[:3] == ["label", "list", "-R"]:\n'
                    f'    print({search_output!r}, end="")\n'
                    f'    raise SystemExit({search_rc})\n'
                    'raise SystemExit(2)\n',
                    encoding='utf-8')
                gh.chmod(0o755)
                path = Path(temp) / 'plan.json'
                self.write_json(path, self.plan([self.exception]))
                output = io.StringIO()
                with mock.patch.dict(os.environ, {
                        'PATH': str(bin_dir) + os.pathsep + os.environ['PATH'],
                        'GH_CALLS': str(calls)}), \
                        contextlib.redirect_stdout(output), \
                        self.assertRaisesRegex(
                            ValueError, '^library exception label unavailable$'):
                    self.action('label', path, 'owner/repo')
                self.assertEqual(output.getvalue(), '')
                commands = calls.read_text(encoding='utf-8').splitlines()
                self.assertEqual(len(commands), 2)
                self.assertTrue(commands[0].startswith('label create '))
                self.assertTrue(commands[1].startswith('label list '))
                self.assertIn('--limit 1000', commands[1])
                self.assertFalse(any(command.startswith('pr create ') for command in commands))

    def test_planner_schema_examples_match_validator(self):
        schema = self.action('schema')
        self.assertIn('"library_admission"', schema)
        self.assertNotIn('"LIBRARY_ADMISSION"', schema)
        self.assertIn('Dotted module paths are accepted for stdlib and admitted imports', schema)
        self.assertIn('Sole no-generic-logic row: none | <specific reason', schema)
        examples = [line.removeprefix('  Example: ') for line in schema.splitlines()
                    if line.startswith('  Example: ')]
        self.assertEqual(len(examples), 3)
        for row in examples:
            self.assertEqual(pilot.validate_admission([row]), [row])

    def test_repair_label_update_carries_exception_label(self):
        completed = subprocess.CompletedProcess([], 0)
        with mock.patch.object(
                pilot._admission.subprocess, 'run', return_value=completed) as run:
            self.action('repair-label', '42', 'owner/repo', 'pilot:needs-fix',
                        'pilot:library-exception')
        self.assertEqual(
            run.call_args.args[0],
            ['gh', 'pr', 'edit', '42', '-R', 'owner/repo', '--remove-label',
             'pilot:needs-fix', '--add-label', 'pilot:library-exception'],
        )

    def test_non_exception_does_not_create_or_return_label(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            self.write_json(path, self.plan([self.standard]))
            with mock.patch.object(pilot._admission.subprocess, 'run') as run:
                label = self.action('label', path, 'owner/repo')
        self.assertEqual(label, '')
        run.assert_not_called()

    def test_new_pr_shell_publishes_exception_label(self):
        value = self.plan([self.exception])
        value['files'] = ['a.txt']
        slot, result = self.run_slot(value)
        self.assertEqual(result.returncode, 0, result.stderr + slot.log.read_text())
        publish = next(call for call in slot.calls_made() if call.startswith('gh pr create '))
        self.assertIn('--label pilot:library-exception', publish)

    def test_new_pr_shell_omits_label_for_non_exception(self):
        value = self.plan([self.standard])
        value['files'] = ['a.txt']
        slot, result = self.run_slot(value)
        self.assertEqual(result.returncode, 0, result.stderr + slot.log.read_text())
        publish = next(call for call in slot.calls_made() if call.startswith('gh pr create '))
        self.assertNotIn('--label', publish)

    def test_unavailable_exception_label_stops_before_writer(self):
        for case, search_output, search_rc in (
                ('near match', 'pilot:library-exception-old\n', '0'),
                ('search failure', 'pilot:library-exception\n', '1')):
            with self.subTest(case=case):
                value = self.plan([self.exception])
                value['files'] = ['a.txt']
                slot, result = self.run_slot(
                    value,
                    TEST_LABEL_CREATE_RC='1',
                    TEST_LABEL_SEARCH_OUTPUT=search_output,
                    TEST_LABEL_SEARCH_RC=search_rc,
                )
                calls = slot.calls_made()
                self.assertEqual(result.returncode, 1)
                self.assertIn(
                    'library exception label unavailable',
                    result.stderr + slot.log.read_text(),
                )
                self.assertEqual(sum(line.startswith('codex ') for line in calls), 1)
                self.assertFalse(any('workspace-write' in line for line in calls))
                self.assertFalse(any(line.startswith('git push ') for line in calls))
                self.assertFalse(any(line.startswith('gh pr create ') for line in calls))


if __name__ == '__main__':
    unittest.main()
