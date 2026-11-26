import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'library_gate', ROOT / 'sup' / 'engine' / 'library_gate.py')
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


def issue(rows, heading='Required libraries'):
    return f"## {heading}\n\n| need | library@version | exact API the writer must call | calling file |\n" \
        '|---|---|---|---|\n' + '\n'.join('| ' + ' | '.join(row) + ' |' for row in rows)


class LibraryGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    def commit(self, files):
        for name, data in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def changed(self, paths):
        path = self.root / 'changed.z'
        path.write_bytes(b'\0'.join(item.encode() for item in paths) + b'\0')
        return path

    def check_import(self, base, changed):
        tree = self.git('write-tree').decode().strip()
        return GATE.check_imports(self.root, base, tree, changed)

    def test_publication_gate_rejects_new_unknown_import(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import totally_unknown_package\n'})
        with self.assertRaisesRegex(ValueError, 'DEPENDENCY_REQUEST'):
            self.check_import(base, self.changed(['module.py']))

    def test_unadmitted_package_refuses(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import fake_distribution\n'})
        with self.assertRaisesRegex(ValueError, 'unapproved import'):
            self.check_import(base, self.changed(['module.py']))

    def test_existing_unapproved_import_is_not_new(self):
        base = self.commit({'module.py': 'import unknown_legacy\n'})
        self.commit({'module.py': 'import unknown_legacy\nvalue = 2\n'})
        self.check_import(base, self.changed(['module.py']))

    def test_import_gate_reads_frozen_git_objects(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n'})
        (self.root / 'module.py').write_text('import unsafe_mutable_worktree\n')
        self.check_import(base, self.changed(['module.py']))

    def test_import_gate_requires_python_312(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n'})
        with mock.patch.object(GATE.sys, 'version_info', (3, 13, 0)):
            with self.assertRaisesRegex(ValueError, 'requires Python 3.12'):
                self.check_import(base, self.changed(['module.py']))

    def test_unknown_import_is_dependency_request(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'import absent_internal\n'})
        with self.assertRaisesRegex(ValueError, 'DEPENDENCY_REQUEST'):
            self.check_import(base, self.changed(['module.py']))

    def test_first_party_module_path_must_exist_in_checked_tree(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'import local_missing\n'})
        with self.assertRaisesRegex(ValueError, 'unapproved import'):
            self.check_import(base, self.changed(['module.py']))

    def test_sibling_directory_import_of_existing_module_is_first_party(self):
        base = self.commit({'sup/author_selfcheck.py': ''})
        self.commit({'sup/author_selfcheck.py': 'import nochange_preflight\n',
                     'sup/nochange_preflight.py': 'value = 1\n'})
        self.check_import(base, self.changed(['sup/author_selfcheck.py']))

    def test_sup_rooted_import_from_tests_is_first_party(self):
        base = self.commit({'sup/tests/check.py': ''})
        self.commit({'sup/tests/check.py': 'import existing_helper\n',
                     'sup/existing_helper.py': 'value = 1\n'})
        self.check_import(base, self.changed(['sup/tests/check.py']))

    def test_import_gate_git_argv_is_hardened(self):
        prefix = GATE.GIT_PREFIX
        self.assertEqual(prefix, ['git', '-c', 'core.hooksPath=/dev/null', '-c',
                                  'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
                                  '-c', 'commit.gpgsign=false'])
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n'})
        changed = self.changed(['module.py'])
        tree = self.git('write-tree').decode().strip()
        original = subprocess.run
        calls = []

        def checked_run(argv, **kwargs):
            calls.append((argv, kwargs.get('env', {})))
            return original(argv, **kwargs)

        with mock.patch.object(GATE.subprocess, 'run', side_effect=checked_run):
            GATE.check_imports(self.root, base, tree, changed)
        self.assertTrue(calls)
        for argv, env in calls:
            with self.subTest(argv=argv):
                self.assertEqual(argv[:len(prefix)], prefix)
                self.assertEqual(env.get('GIT_NO_REPLACE_OBJECTS'), '1')

    def test_new_unresolved_relative_import_refuses(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'from . import helper\n'})
        with self.assertRaisesRegex(ValueError, 'unresolved relative import'):
            self.check_import(base, self.changed(['module.py']))

    def test_import_gate_git_and_parse_errors_fail_closed(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'def broken(:\n'})
        with self.assertRaisesRegex(ValueError, 'source parse failed'):
            self.check_import(base, self.changed(['module.py']))

    def test_added_python_file_has_empty_base_import_set(self):
        base = self.commit({'old.py': ''})
        self.commit({'old.py': '', 'new.py': 'import sys\n'})
        self.check_import(base, self.changed(['new.py']))

    def test_deleted_python_file_is_skipped(self):
        base = self.commit({'gone.py': 'import unknown_old\n'})
        (self.root / 'gone.py').unlink()
        self.git('add', '-u')
        self.git('commit', '-qm', 'delete')
        self.check_import(base, self.changed(['gone.py']))

    def test_opted_profile_requires_table_for_new_and_repair_issues(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            with tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'issue.md'
                path.write_text('## no table\n')
                with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
                    GATE.validate_issue(path)

    def test_profile_without_opt_in_keeps_legacy_issue_fixtures(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'issue.md'
            path.write_text('## no table\n')
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(GATE.validate_issue(path), 0)

    def test_profile_loader_accepts_only_opt_in_value_one(self):
        spec = importlib.util.spec_from_file_location(
            'pilot_profile', ROOT / 'sup' / 'engine' / 'pilot_profile.py')
        profile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(profile)
        base = ('PILOT_PROFILE_NAME=sample\nPILOT_PRODUCT_REPO=a/b\n'
                'PILOT_PRODUCT_DIR=/tmp\nPILOT_HOME=/tmp\n'
                'PILOT_STATE_DIR=/tmp\nPILOT_LOG_FILE=/tmp/log\n')
        self.assertEqual(profile.parse(base + 'PILOT_REQUIRE_REQUIRED_LIBRARIES=1\n', 'sample')
                         ['PILOT_REQUIRE_REQUIRED_LIBRARIES'], '1')
        with self.assertRaises(profile.ProfileError):
            profile.parse(base + 'PILOT_REQUIRE_REQUIRED_LIBRARIES=true\n', 'sample')

    def test_plan_admission_matches_need_provider_api_and_calling_file(self):
        row = ['AST', 'ast (stdlib)', 'ast.parse', 'sup/engine/library_gate.py']
        admission = ['AST | ast | ast.parse | Python 3.12 docs | sup/engine/library_gate.py']
        with tempfile.TemporaryDirectory() as temp:
            ip = Path(temp) / 'issue.md'
            pp = Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': admission}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
                for index in (0, 1, 2, 4):
                    changed = admission[0].split(' | ')
                    changed[index] += '_wrong'
                    pp.write_text(json.dumps({'library_admission': [' | '.join(changed)]}))
                    with self.subTest(field=index), self.assertRaisesRegex(
                            ValueError, 'does not match Required libraries'):
                        GATE.bind_plan(ip, pp)

    def test_table_and_plan_fields_share_normalization(self):
        cases = [
            (['API', 'ast (stdlib)', '`ast.parse`', 'sup/x.py'],
             "API | ast | 'ast.parse' | receipt | sup/x.py"),
            (['API', 'ast (stdlib)', r'ast.parse\|ast.walk', 'sup/x.py'],
             'API | ast | ast.parseLIBGATE_ESCAPED_PIPEast.walk | receipt | sup/x.py'),
        ]
        for row, plan in cases:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as temp:
                ip = Path(temp) / 'issue.md'
                pp = Path(temp) / 'plan.json'
                ip.write_text(issue([row]))
                pp.write_text(json.dumps({'library_admission': [plan]}))
                with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                    GATE.bind_plan(ip, pp)
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([['x', 'ast (stdlib)', 'x', 'x.py']]))
            pp.write_text(json.dumps({'library_admission': [' | '.join(['x' * 80] * 5)]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                with self.assertRaisesRegex(ValueError, '300 characters'):
                    GATE.bind_plan(ip, pp)

    def test_stdlib_table_provider_maps_to_bare_plan_module(self):
        self.assertEqual(GATE._required_section(issue([
            ['AST', 'ast (stdlib)', 'ast.parse', 'sup/x.py']]))['rows'][0][1], 'ast (stdlib)')

    def test_package_table_provider_must_match_bootstrap_version(self):
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'fake@9.9', 'x.api', 'x.py']]))

    def test_none_and_exception_rows_match_their_exact_forms(self):
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text('## Required libraries\n\nNone: the change only wires existing in-repo helpers\n\n'
                          'Existing helpers: repo:sup/engine/x.py#helper\n')
            pp.write_text(json.dumps({'library_admission': ['none | no generic logic is added']}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
            exception_issue = issue([[
                'exception: parse this format', 'exception',
                'candidate libraries lack recovery; spec: SPEC-2 section 1',
                'sup/x.py; edge-case tests: malformed input; bypass tests: bypass input',
            ]])
            ip.write_text(exception_issue)
            exception_row = (
                'exception | parse this format | candidate libraries lack recovery | '
                'SPEC-2 section 1 | edge-case tests:malformed input; '
                'bypass tests:bypass input')
            pp.write_text(json.dumps({'library_admission': [exception_row]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
                pp.write_text(json.dumps({'library_admission': [exception_row.replace(
                    'malformed input', 'wrong input')]}))
                with self.assertRaisesRegex(ValueError, 'does not match Required libraries'):
                    GATE.bind_plan(ip, pp)

    def test_first_party_provider_matches_exact_helper_row(self):
        row = ['Use helper', 'repo:sup/engine/tooling_admission.py#admitted_libraries',
               'admitted_libraries', 'sup/engine/library_gate.py']
        self.assertTrue(GATE.is_repo_provider(row[1]))
        self.assertFalse(GATE.is_repo_provider('repo:../bad.py#helper'))
        self.assertFalse(GATE.is_repo_provider('repo:sup/./x.py#helper'))
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': [
                'Use helper | repo:sup/engine/tooling_admission.py#admitted_libraries | '
                'admitted_libraries | docs | sup/engine/library_gate.py']}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)

    def test_required_libraries_table_grammar_is_exact(self):
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'ast (stdlib)', 'x', 'x.py'],
                                          ['x', 'ast (stdlib)', 'x', 'x.py']]))
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'ast (stdlib)', 'x']]))

    def test_imports_in_try_and_conditional_blocks_are_checked(self):
        for source in ('try:\n import unknown_x\nexcept ImportError:\n pass\n',
                       'if True:\n import unknown_x\n'):
            with self.subTest(source=source):
                base = self.commit({'module.py': ''})
                self.commit({'module.py': source})
                with self.assertRaisesRegex(ValueError, 'unapproved import'):
                    self.check_import(base, self.changed(['module.py']))

    def test_shell_only_changes_skip_python_minor_refusal(self):
        base = self.commit({'run.sh': 'true\n'})
        self.commit({'run.sh': 'echo ok\n'})
        with mock.patch.object(GATE.sys, 'version_info', (3, 13, 0)):
            self.check_import(base, self.changed(['run.sh']))


if __name__ == '__main__':
    unittest.main()
