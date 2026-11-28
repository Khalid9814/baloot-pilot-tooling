"""Direct-round CLI and legacy waiver tests."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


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
            "print(json.dumps(responses[sys.argv[1]]))\n", encoding='utf-8')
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
        env, _ = self.gh_fixture({'pr': 'not-json', 'issue': {'body': ''}})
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
                                  'issue': 'bad'})
        result = self.run_gate('no-files', env=env)
        self.assertEqual(result.stderr.decode().splitlines(),
                         ['DEPENDENCY_REQUEST: malformed GitHub JSON'])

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

    def test_direct_round_skips_two_legacy_prose_rows(self):
        rows = {
            'sup/add-lesson.sh': '# LIBRARY_ADMISSION: fixed CLI and lock | Bash@5 | '
            'positional checks, flock fd 9 | Bash Reference positional parameters/conditional '
            '(2026-11-24) | sup/add-lesson.sh\n',
            'sup/cmdlink/sync-payload.sh': '# LIBRARY_ADMISSION: periodic recovery dispatch | '
            'Python@3.12 stdlib | pathlib.Path, flock via helper | Python 3.12 pathlib/fcntl '
            '(2026-11-24) | sup/cmdlink/sync-payload.sh\n',
        }
        for path, content in rows.items():
            self.commit(path, content)
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        from sup.engine.direct_round_gate import check_admission_truth
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_cli_sweeps_main_with_legacy_exemptions(self):
        repo = Path(__file__).parents[2]
        main = subprocess.run(['git', 'rev-parse', 'origin/main'], cwd=repo,
                              stdout=subprocess.PIPE, check=True).stdout.decode().strip()
        self.issue_file.write_text(
            '## Required libraries\n\nNone: the change only wires existing in-repo helpers\n\n'
            'Existing helpers: repo:sup/engine/library_gate.py#validate_issue\n', encoding='utf-8')
        self.pr_file.write_text('## LIBRARY_ADMISSION\n\n```text\n'
                                'none | no generic logic is added\n```\n', encoding='utf-8')
        command = [sys.executable, '-I', '-B', str(ENTRY), 'direct-round', '--checkout',
                   str(repo), '--pr', '525', '--repo', 'owner/repo', '--base', main,
                   '--head', main, '--issue-body-file', str(self.issue_file),
                   '--pr-body-file', str(self.pr_file)]
        result = subprocess.run(command, env=self.env, stdout=subprocess.PIPE,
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
                self.assertIn('DEPENDENCY_REQUEST: untrue library admission row:', refusal)
                token = 'positional check' if index == 0 else 'flock via helpe'
                self.assertIn(f'API not found in {path}: {token}', refusal)

    def test_direct_round_refuses_copied_legacy_prose_rows(self):
        from sup.engine.direct_round_gate import check_admission_truth
        content = ('# LIBRARY_ADMISSION: fixed CLI and lock | Bash@5 | positional checks, '
                   'flock fd 9 | Bash Reference positional parameters/conditional '
                   '(2026-11-24) | sup/add-lesson.sh\n')
        self.commit('copy.sh', content)
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        self.assertTrue(check_admission_truth(self.root, tree))

    def test_direct_round_refuses_legacy_duplicate_in_same_file_and_body(self):
        from sup.engine.direct_round_gate import check_admission_truth
        row = ('fixed CLI and lock | Bash@5 | positional checks, flock fd 9 | '
               'Bash Reference positional parameters/conditional (2026-11-24) | '
               'sup/add-lesson.sh')
        source = ('# LIBRARY_ADMISSION: ' + row + '\n# LIBRARY_ADMISSION: ' + row + '\n')
        self.commit('sup/add-lesson.sh', source)
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(len(refusals), 1)
        body_refusals = check_admission_truth(self.root, tree, [row])
        self.assertEqual(len(body_refusals), 2)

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
