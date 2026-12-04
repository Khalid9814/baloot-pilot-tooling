"""Direct-round CLI and legacy waiver tests."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ENTRY = Path(__file__).parents[1] / 'engine' / 'tooling_admission.py'
REPO_ROW = ('CLI | argparse | ArgumentParser, add_argument, parse_args | '
            'Python 3.12 Library Reference, argparse, checked 2026-11-27 | src/change.py')
ISSUE = ('## Required libraries\n\n| need | library@version | exact API the writer must call | calling file |\n'
         '| --- | --- | --- | --- |\n| CLI | argparse (stdlib) | ArgumentParser, add_argument, parse_args | '
         'src/change.py |\n')
PR = '## LIBRARY_ADMISSION\n\n```text\n' + REPO_ROW + '\n```\n'
SOURCE = ('import argparse\nparser = argparse.ArgumentParser()\n'
          "parser.add_argument('--value')\nparser.parse_args()\n")


class DirectRoundCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        self.commit('src/change.py', SOURCE)
        self.base = self.git('rev-parse', 'HEAD').decode().strip()
        self.commit('src/change.py', SOURCE + '\nimport math\n')
        self.head = self.git('rev-parse', 'HEAD').decode().strip()
        self.issue_file = Path(self.tmp.name) / 'issue.md'
        self.pr_file = Path(self.tmp.name) / 'pr.md'
        self.write_bodies(ISSUE, PR)
        self.env = os.environ.copy()
        self.env.pop('PYTHONPATH', None)
        self.env['PATH'] = os.environ['PATH']

    def git(self, *args):
        result = subprocess.run(['git', *args], cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return result.stdout

    def commit(self, path, data):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding='utf-8')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'fixture')

    def write_bodies(self, issue, pr):
        self.issue_file.write_text(issue, encoding='utf-8')
        self.pr_file.write_text(pr, encoding='utf-8')

    def run_gate(self, *extra, env=None, head=None):
        command = [sys.executable, '-I', '-B', str(ENTRY), 'direct-round',
                   '--checkout', str(self.root), '--pr', '525', '--repo', 'owner/repo',
                   '--base', self.base, '--head', head or self.head]
        if extra != ('no-files',):
            command += ['--issue-body-file', str(self.issue_file),
                        '--pr-body-file', str(self.pr_file)]
        else:
            extra = ()
        command += list(extra)
        return subprocess.run(command, env=env or self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, check=False)

    def assert_refusal(self, result, message):
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.decode().splitlines(), [message])

    def gh_fixture(self, responses, fail=''):
        bindir = Path(self.tmp.name) / 'bin'
        bindir.mkdir(exist_ok=True)
        log = Path(self.tmp.name) / 'gh-argv.jsonl'
        script = bindir / 'gh'
        script.write_text(
            '#!/usr/bin/env python3\nimport json, os, sys\n'
            "open(os.environ['GH_LOG'], 'a').write(json.dumps(sys.argv[1:])+'\\n')\n"
            f"if {fail!r} and sys.argv[1:3] == {fail!r}: sys.exit(7)\n"
            f"responses = json.loads({json.dumps(responses)!r})\n"
            "response = responses[sys.argv[1]]\n"
            "if isinstance(response, dict) and '__raw__' in response:\n"
            "    sys.stdout.write(response['__raw__'])\n"
            "else:\n"
            "    print(json.dumps(response))\n", encoding='utf-8')
        script.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(bindir) + os.pathsep + env['PATH']
        env['GH_LOG'] = str(log)
        return env, log

    def test_direct_round_passes_bound_issue_and_import_diff(self):
        before = self.git('status', '--porcelain')
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stderr, b'')
        self.assertEqual(self.git('status', '--porcelain'), before)

    def test_direct_round_refuses_malformed_required_libraries(self):
        self.write_bodies('## Required libraries\n\nmissing\n', PR)
        self.assert_refusal(self.run_gate(), 'DEPENDENCY_REQUEST: malformed Required libraries')

    def test_direct_round_refuses_mismatched_pr_admission(self):
        self.write_bodies(ISSUE, PR.replace('CLI | argparse', 'CLI changed | argparse'))
        result = self.run_gate()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.decode().splitlines()[0],
                         'DEPENDENCY_REQUEST: library admission does not match Required libraries')

    def test_direct_round_accepts_planner_receipt_different_from_writer_receipt(self):
        writer_receipt = 'Writer docs, checked 2026-12-01'
        planner_receipt = 'Planner docs, checked 2026-12-02'
        writer_row = REPO_ROW.replace('Python 3.12 Library Reference, argparse, checked 2026-11-27',
                                      writer_receipt)
        planner_row = REPO_ROW.replace('Python 3.12 Library Reference, argparse, checked 2026-11-27',
                                       planner_receipt)
        issue_body = (ISSUE + '\n## LIBRARY_ADMISSION\n\n```text\n'
                      + writer_row + '\n```\n')
        pr_body = PR.replace(REPO_ROW, planner_row)
        self.write_bodies(issue_body, pr_body)
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stderr, b'')

    def test_direct_round_ignores_malformed_writer_section_as_on_main(self):
        issue_body = ISSUE + '\n## LIBRARY_ADMISSION\n\n```text\nnot a row\n```\n'
        self.write_bodies(issue_body, PR)
        result = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(result.stderr, b'')

    def test_direct_round_refuses_unapproved_import_on_base_head_diff(self):
        self.commit('src/change.py', SOURCE + '\nimport unknown_direct_round_package\n')
        head = self.git('rev-parse', 'HEAD').decode().strip()
        result = self.run_gate(head=head)
        self.assert_refusal(result, 'DEPENDENCY_REQUEST: unapproved import '
                            'unknown_direct_round_package in src/change.py')

    def test_direct_round_uses_trusted_base_not_merge_base_or_worktree(self):
        self.assertEqual(self.run_gate().returncode, 0)
        (self.root / 'src/change.py').write_text('import edited_worktree_only\n', encoding='utf-8')
        self.assertEqual(self.run_gate().returncode, 0)

    def test_direct_round_body_files_make_no_gh_call(self):
        env, log = self.gh_fixture({})
        result = self.run_gate(env=env)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertFalse(log.exists())

    def test_direct_round_fetches_only_pr_and_issue_bodies(self):
        env, log = self.gh_fixture({'pr': {'body': PR,
                                           'closingIssuesReferences': [{'number': 12}]},
                                    'issue': {'body': ISSUE}})
        result = self.run_gate('no-files', env=env)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertEqual(calls, [['pr', 'view', '525', '-R', 'owner/repo', '--json',
                                  'body,closingIssuesReferences'],
                                 ['issue', 'view', '12', '-R', 'owner/repo', '--json', 'body']])

    def test_direct_round_refuses_ambiguous_linked_issues(self):
        env, _ = self.gh_fixture({'pr': {'body': '', 'closingIssuesReferences':
                                         [{'number': 1}, {'number': 2}]}, 'issue': {'body': ''}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: expected exactly one linked issue')

    def test_direct_round_refuses_zero_linked_issues(self):
        env, _ = self.gh_fixture({'pr': {'body': '', 'closingIssuesReferences': []},
                                  'issue': {'body': ''}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: expected exactly one linked issue')

    def test_direct_round_refuses_malformed_github_json(self):
        env, _ = self.gh_fixture({'pr': {'__raw__': '{not valid json'}, 'issue': {'body': ''}})
        result = self.run_gate('no-files', env=env)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.decode().splitlines(),
                         ['DEPENDENCY_REQUEST: malformed GitHub JSON'])

    def test_direct_round_refuses_gh_failure(self):
        env, _ = self.gh_fixture({'pr': {}, 'issue': {}}, ['pr', 'view'])
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: cannot read PR body')

    def test_direct_round_refuses_issue_gh_failure(self):
        responses = {'pr': {'body': PR, 'closingIssuesReferences': [{'number': 12}]},
                     'issue': {}}
        env, _ = self.gh_fixture(responses, ['issue', 'view'])
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: cannot read issue body')

    def test_direct_round_refuses_invalid_body_json(self):
        env, _ = self.gh_fixture({'pr': {'body': PR, 'closingIssuesReferences': [{'number': 12}]},
                                  'issue': {'__raw__': '{not valid json'}})
        result = self.run_gate('no-files', env=env)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.decode().splitlines(),
                         ['DEPENDENCY_REQUEST: malformed GitHub JSON'])

    def test_direct_round_refuses_null_pr_body(self):
        env, _ = self.gh_fixture({'pr': {'body': None, 'closingIssuesReferences': [{'number': 12}]},
                                  'issue': {'body': ISSUE}})
        self.assert_refusal(
            self.run_gate('no-files', env=env),
            'DEPENDENCY_REQUEST: library admission does not match Required libraries')

    def test_direct_round_refuses_non_string_pr_body(self):
        env, _ = self.gh_fixture({'pr': {'body': 4, 'closingIssuesReferences': [{'number': 12}]},
                                  'issue': {'body': ISSUE}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: malformed GitHub JSON')

    def test_direct_round_refuses_non_list_closing_issue_references(self):
        env, _ = self.gh_fixture({'pr': {'body': PR, 'closingIssuesReferences': None},
                                  'issue': {'body': ISSUE}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: expected exactly one linked issue')

    def test_direct_round_refuses_non_integer_issue_number(self):
        env, _ = self.gh_fixture({'pr': {'body': PR, 'closingIssuesReferences': [{'number': '12'}]},
                                  'issue': {'body': ISSUE}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: malformed GitHub JSON')

    def test_direct_round_refuses_null_issue_body(self):
        env, _ = self.gh_fixture({'pr': {'body': PR, 'closingIssuesReferences': [{'number': 12}]},
                                  'issue': {'body': None}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: malformed Required libraries')

    def test_direct_round_refuses_non_string_issue_body(self):
        env, _ = self.gh_fixture({'pr': {'body': PR, 'closingIssuesReferences': [{'number': 12}]},
                                  'issue': {'body': 7}})
        self.assert_refusal(self.run_gate('no-files', env=env),
                            'DEPENDENCY_REQUEST: malformed GitHub JSON')

    def test_direct_round_refuses_missing_body_file_with_normalized_oserror(self):
        result = self.run_gate('--issue-body-file', str(self.issue_file.with_name('missing.md')),
                               '--pr-body-file', str(self.pr_file))
        self.assert_refusal(result, 'DEPENDENCY_REQUEST: direct-round setup failed')

    def test_direct_round_reads_body_files_as_utf8(self):
        self.issue_file.write_bytes(b'\xff')
        self.assert_refusal(self.run_gate(), 'DEPENDENCY_REQUEST: direct-round setup failed')

    def test_direct_round_refuses_nonpositive_pr_number(self):
        command = self._command('--pr', '0')
        result = subprocess.run(command, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        self.assert_refusal(result, 'DEPENDENCY_REQUEST: PR number must be positive')

    def test_direct_round_refuses_missing_and_invalid_arguments_exactly(self):
        for extra in (('--head',), ('--pr', 'not-a-number')):
            with self.subTest(extra=extra):
                result = subprocess.run(self._command(*extra), env=self.env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        check=False)
                self.assert_refusal(
                    result, 'DEPENDENCY_REQUEST: missing or invalid direct-round arguments')

    def _command(self, *extra):
        return [sys.executable, '-I', '-B', str(ENTRY), 'direct-round', '--checkout',
                str(self.root), '--pr', '525', '--repo', 'owner/repo', '--base', self.base,
                '--head', self.head, '--issue-body-file', str(self.issue_file),
                '--pr-body-file', str(self.pr_file), *extra]

    def test_direct_round_refuses_non_python_312_runtime(self):
        from sup.engine import direct_round_gate
        printed = []
        with mock.patch.object(direct_round_gate.sys, 'version_info', (3, 11)):
            with mock.patch.object(direct_round_gate, 'print',
                                   side_effect=lambda message, **_kwargs: printed.append(message),
                                   create=True):
                status = direct_round_gate.action([])
        self.assertEqual(status, 1)
        self.assertEqual(printed, ['DEPENDENCY_REQUEST: Python 3.12 required'])

    def test_direct_round_refuses_invalid_trusted_base(self):
        self.assert_refusal(self.run_gate('--base', 'deadbeef'),
                            'DEPENDENCY_REQUEST: trusted base is not a commit')

    def test_direct_round_refuses_invalid_pushed_head(self):
        self.assert_refusal(self.run_gate(head='absent-ref'),
                            'DEPENDENCY_REQUEST: pushed head is not a commit')

    def test_direct_round_refuses_single_body_file_flag(self):
        command = [sys.executable, '-I', '-B', str(ENTRY), 'direct-round', '--checkout',
                   str(self.root), '--pr', '525', '--repo', 'o/r', '--base', self.base,
                   '--head', self.head, '--issue-body-file', str(self.issue_file)]
        result = subprocess.run(command, env=self.env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        self.assert_refusal(result, 'DEPENDENCY_REQUEST: body file flags must be supplied together')

    def test_direct_round_forces_required_libraries_environment(self):
        self.write_bodies('bad', PR)
        env = self.env.copy()
        env.pop('PILOT_REQUIRE_REQUIRED_LIBRARIES', None)
        self.assert_refusal(self.run_gate(env=env),
                            'DEPENDENCY_REQUEST: malformed Required libraries')

    def test_direct_round_forces_required_libraries_over_caller_environment(self):
        self.write_bodies('bad', PR)
        env = self.env.copy()
        env['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '0'
        self.assert_refusal(self.run_gate(env=env),
                            'DEPENDENCY_REQUEST: malformed Required libraries')

    def test_direct_round_uses_nul_changed_paths(self):
        path = 'src/new\nline.py'
        self.commit(path, 'import unknown_direct_round_package\n')
        head = self.git('rev-parse', 'HEAD').decode().strip()
        result = self.run_gate(head=head)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.decode(), 'DEPENDENCY_REQUEST: unapproved import '
                         f'unknown_direct_round_package in {path}\n')

    def test_direct_round_preserves_pilot_default_behavior(self):
        env = self.env.copy()
        env.pop('PILOT_REQUIRE_REQUIRED_LIBRARIES', None)
        for action, args in (('required-issue', [str(self.issue_file)]),
                             ('required-plan', [str(self.issue_file), str(self.pr_file)])):
            result = subprocess.run([sys.executable, '-I', '-B', str(ENTRY), action, *args],
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    check=False)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
        paths = Path(self.tmp.name) / 'paths'
        paths.write_bytes(b'src/change.py\0')
        tree = self.git('rev-parse', 'HEAD^{tree}').decode().strip()
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(ENTRY), 'required-imports', str(self.root),
             self.base, tree, str(paths)], env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())

    def test_direct_round_refuses_edited_legacy_prose_rows(self):
        from sup.engine.direct_round_gate import check_admission_truth
        variants = [('sup/add-lesson.sh', 'fixed CLI and lock | Bash@5 | positional checks, '
                     'flock fd 9 | Bash Reference positional parameters/conditional '
                     '(2026-11-24) | sup/add-lesson.sh', 'positional checks', 'positional check'),
                    ('sup/cmdlink/sync-payload.sh', 'periodic recovery dispatch | '
                     'Python@3.12 stdlib | pathlib.Path, flock via helper | Python 3.12 '
                     'pathlib/fcntl (2026-11-24) | sup/cmdlink/sync-payload.sh',
                     'flock via helper', 'flock via helpe')]
        for index, (path, original, edited, missing) in enumerate(variants):
            with self.subTest(path=path):
                if index:
                    self.git('rm', '-q', 'sup/add-lesson.sh')
                content = ('# LIBRARY_ADMISSION: ' + original.replace(edited, missing, 1) +
                           '\npathlib.Path\n')
                self.commit(path, content)
                tree = self.git('rev-parse', 'HEAD').decode().strip()
                refusal = check_admission_truth(self.root, tree)[0]
                normalized = original.replace(edited, missing, 1)
                token = 'positional check' if index == 0 else 'flock via helpe'
                self.assertEqual(refusal,
                                 f'DEPENDENCY_REQUEST: untrue library admission row: '
                                 f'{normalized} | API not found in {path}: {token}')

    def test_direct_round_refuses_copied_legacy_prose_rows(self):
        from sup.engine.direct_round_gate import check_admission_truth
        rows = self._legacy_rows()
        self.commit('copy.sh', '# LIBRARY_ADMISSION: ' + rows['sup/add-lesson.sh'] + '\n')
        self.commit('copy.py', '# LIBRARY_ADMISSION: ' + rows['sup/cmdlink/sync-payload.sh'] + '\n')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(refusals, [
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{rows["sup/cmdlink/sync-payload.sh"]} | API not found in copy.py: Path',
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{rows["sup/add-lesson.sh"]} | API not found in copy.sh: positional checks',
        ])

    def test_direct_round_refuses_prefixed_legacy_prose_row(self):
        from sup.engine.direct_round_gate import check_admission_truth
        row = self._legacy_rows()['sup/add-lesson.sh']
        extended = row + ' | copied text'
        self.commit('sup/add-lesson.sh', '# LIBRARY_ADMISSION: ' + extended + '\n')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        self.assertEqual(check_admission_truth(self.root, tree), [
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{extended} | API not found in sup/add-lesson.sh: positional checks'])

    def test_direct_round_refuses_legacy_duplicate_in_same_file_and_body(self):
        from sup.engine.direct_round_gate import check_admission_truth
        row = self._legacy_rows()['sup/add-lesson.sh']
        source = ('# LIBRARY_ADMISSION: ' + row + '\n# LIBRARY_ADMISSION: ' + row + '\n')
        self.commit('sup/add-lesson.sh', source)
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(refusals, [
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{row} | API not found in sup/add-lesson.sh: positional checks'])
        body_refusals = check_admission_truth(self.root, tree, [row])
        self.assertEqual(body_refusals, [
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{row} | API not found in sup/add-lesson.sh: positional checks',
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{row} | API not found in sup/add-lesson.sh: positional checks'])

    def _legacy_rows(self):
        return {
            'sup/add-lesson.sh': ('fixed CLI and lock | Bash@5 | positional checks, flock fd 9 | '
                                  'Bash Reference positional parameters/conditional '
                                  '(2026-11-24) | sup/add-lesson.sh'),
            'sup/cmdlink/sync-payload.sh': ('periodic recovery dispatch | Python@3.12 stdlib | '
                                            'pathlib.Path, flock via helper | Python 3.12 '
                                            'pathlib/fcntl (2026-11-24) | '
                                            'sup/cmdlink/sync-payload.sh'),
        }

    def test_direct_round_skips_two_legacy_prose_rows(self):
        from sup.engine.direct_round_gate import check_admission_truth
        rows = self._legacy_rows()
        for path, row in rows.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            content = '# LIBRARY_ADMISSION: ' + row + '\n'
            if path.endswith('add-lesson.sh'):
                parts = row.split(' | ')
                content = '# LIBRARY_ADMISSION: ' + ' | '.join(parts[:3]) + ' |\n'
                content += '# ' + ' | '.join(parts[3:]) + '\n'
            target.write_text(content, encoding='utf-8')
            self.git('add', '--', path)
        self.git('commit', '-qm', 'legacy fixture')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_refuses_pr_body_copy_of_legacy_prose_row(self):
        from sup.engine.direct_round_gate import check_admission_truth
        row = self._legacy_rows()['sup/add-lesson.sh']
        path = 'sup/add-lesson.sh'
        parts = row.split(' | ')
        content = '# LIBRARY_ADMISSION: ' + ' | '.join(parts[:3]) + ' |\n'
        content += '# ' + ' | '.join(parts[3:]) + '\n'
        self.commit(path, content)
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [
            'DEPENDENCY_REQUEST: untrue library admission row: '
            f'{row} | API not found in {path}: positional checks'])

    def test_direct_round_validates_issue_before_plan_binding(self):
        from sup.engine import direct_round_gate

        class Admission:
            def _admission_rows(self, _body):
                return []

        class Gate:
            def __init__(self):
                self.validated = False
                self.bound = False
                self.imports_checked = False

            def _git(self, _root, *args):
                if args[0] == 'rev-parse' and args[1].endswith('^{tree}'):
                    return b'tree-id\n'
                if args[0] == 'rev-parse':
                    return b'commit-id\n'
                return b''

            def validate_issue(self, _path):
                self.validated = True
                raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')

            def bind_plan(self, _issue, _plan):
                self.bound = True

            def check_imports(self, *_args):
                self.imports_checked = True

        gate = Gate()
        printed = []
        args = ['--checkout', str(self.root), '--pr', '525', '--repo', 'owner/repo',
                '--base', self.base, '--head', self.head, '--issue-body-file',
                str(self.issue_file), '--pr-body-file', str(self.pr_file)]
        original_environment_value = os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES')
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '0'}):
            with mock.patch.object(direct_round_gate, '_trusted_helpers',
                                   return_value=(Admission(), gate)):
                with mock.patch.object(direct_round_gate, 'check_admission_truth',
                                       return_value=[]):
                    with mock.patch.object(direct_round_gate, 'print',
                                           side_effect=lambda message, **_kwargs:
                                           printed.append(message), create=True):
                        status = direct_round_gate.action(args)
        if original_environment_value is None:
            self.assertNotIn('PILOT_REQUIRE_REQUIRED_LIBRARIES', os.environ)
        else:
            self.assertEqual(os.environ['PILOT_REQUIRE_REQUIRED_LIBRARIES'],
                             original_environment_value)
        self.assertEqual(status, 1)
        self.assertEqual(printed, ['DEPENDENCY_REQUEST: malformed Required libraries'])
        self.assertTrue(gate.validated)
        self.assertFalse(gate.bound)
        self.assertTrue(gate.imports_checked)

    def test_direct_round_cli_refuses_unused_csv_reader_admission(self):
        path = 'sup/decision_inventory.py'
        self.commit(path, 'def inventory():\n    return []\n')
        head = self.git('rev-parse', 'HEAD').decode().strip()
        issue = ('## Required libraries\n\n| need | library@version | exact API the writer must call | '
                 'calling file |\n| --- | --- | --- | --- |\n| Read CSV | csv (stdlib) | csv.reader | '
                 f'{path} |\n')
        row = ('Read CSV | csv | csv.reader | Python 3.12 Library Reference, csv, '
               f'checked 2026-11-27 | {path}')
        self.write_bodies(issue, f'## LIBRARY_ADMISSION\n\n```text\n{row}\n```\n')
        result = self.run_gate(head=head)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f'API not found in {path}: reader', result.stderr.decode())


if __name__ == '__main__':
    unittest.main()
