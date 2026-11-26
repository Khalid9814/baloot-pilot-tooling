"""Named-test issue parsing and candidate-tree admission regressions."""
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from contextlib import redirect_stdout
from importlib.metadata import version

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'sup' / 'engine'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load('tooling_testgate', ENGINE / 'tooling_testgate.py')
admission = load('tooling_admission', ENGINE / 'tooling_admission.py')
profile = load('pilot_profile', ENGINE / 'pilot_profile.py')
library_gate = load('library_gate', ENGINE / 'library_gate.py')
gate.configure_git(library_gate._git, library_gate._tree_paths)


class NamedTestParser(unittest.TestCase):
    def parse(self, header, rows, prefix=''):
        return gate.parse_requirements(
            prefix + '| Case | ' + header + ' | Test file |\n'
            '|---|---|---|\n' + ''.join(f'| x | {row} | {file} |\n'
                                               for row, file in rows))

    def test_no_table_is_explicit(self):
        self.assertEqual(gate.parse_requirements('No table here')['status'],
                         'no_named_test_table')

    def test_exact_headers_and_normalization(self):
        for header in ('Named test', 'Required test', 'Named test method', ' nAmEd   TeSt '):
            with self.subTest(header=header):
                result = self.parse(header, [('`test_one`', '')])
                self.assertEqual(result['requirements'][0]['name'], 'test_one')

    def test_class_names_existing_and_file(self):
        result = self.parse('Named test', [('existing: Case.test_one', '`sup/tests/a.py`')])
        self.assertEqual(result['requirements'], [
            {'name': 'Case.test_one', 'existing': True, 'file': 'sup/tests/a.py'}])

    def test_multiple_tables_aggregate(self):
        text = ('| Named test |\n|---|\n| test_a |\n\n'
                '| Required test |\n|---|\n| test_b |\n')
        self.assertEqual([item['name'] for item in gate.parse_requirements(text)['requirements']],
                         ['test_a', 'test_b'])

    def test_matching_header_with_malformed_rows_refuses(self):
        with self.assertRaisesRegex(ValueError, 'malformed name'):
            self.parse('Named test', [('description and prose', '')])
        with self.assertRaisesRegex(ValueError, 'malformed name'):
            self.parse('Named test', [('', '')])

    def test_raw_row_widths_refuse(self):
        malformed = (
            '| Named test |\n|---|\n| test_a | test_b |\n',
            '| Named test | Note |\n|---|---|\n| test_a |\n',
        )
        for text in malformed:
            with self.subTest(text=text), self.assertRaisesRegex(
                    ValueError, 'malformed rows'):
                gate.parse_requirements(text)

    def test_unrelated_malformed_table_does_not_hide_named_test_table(self):
        text = ('| Item | Notes |\n|---|---|\n| example |\n\n'
                '| Named test |\n|---|\n| test_required |\n')
        result = gate.parse_requirements(text)
        self.assertEqual(result['status'], 'named_test_table')
        self.assertEqual([item['name'] for item in result['requirements']],
                         ['test_required'])

    def test_malformed_named_test_table_still_refuses_with_unrelated_table(self):
        text = ('| Item | Notes |\n|---|---|\n| example |\n\n'
                '| Named test | Note |\n|---|---|\n| test_required |\n')
        with self.assertRaisesRegex(ValueError, 'malformed rows'):
            gate.parse_requirements(text)

    def test_unrelated_malformed_table_alone_has_no_named_test_table(self):
        text = '| Item | Notes |\n|---|---|\n| example |\n'
        self.assertEqual(gate.parse_requirements(text),
                         {'status': 'no_named_test_table', 'requirements': []})

    def test_markdown_table_rule_capture_is_version_pinned(self):
        self.assertEqual(version('markdown-it-py'), '3.0.0')
        self.assertIs(gate._markdown_table_rule.__globals__.get('escapedSplit'),
                      gate._markdown_escaped_split)

    def test_table_rule_captures_raw_cell_widths(self):
        texts = (
            '| Named test | Note |\n|---|---|\n| test_a | `a\\|b` |\n',
            '| Named test | Note |\n|---|---|\n| test_a | a\\\\|b |\n',
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(gate.parse_requirements(text)['requirements'][0]['name'],
                                 'test_a')
                tokens = gate._markdown_with_raw_cell_counts().parse(text)
                table = next(token for token in tokens if token.type == 'table_open')
                self.assertEqual(table.meta['raw_cell_counts'], [2, 2])

    def test_multi_name_cell_refuses(self):
        with self.assertRaisesRegex(ValueError, 'malformed name'):
            self.parse('Named test', [('test_a, test_b', '')])

    def test_missing_cell_refuses(self):
        text = '| Named test | Note |\n|---|---|\n| test_a |\n'
        with self.assertRaisesRegex(ValueError, 'malformed rows'):
            gate.parse_requirements(text)

    def test_ambiguous_header_and_file_columns_refuse(self):
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            gate.parse_requirements('| Named test | Required test |\n|---|---|\n| test_a | test_b |')
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            gate.parse_requirements(
                '| Named test | File | Test file |\n|---|---|---|\n| test_a | | |')

    def test_conflicting_duplicate_names_refuse(self):
        text = ('| Named test | File |\n|---|---|\n'
                '| test_a | sup/tests/a.py |\n| test_a | sup/tests/b.py |\n')
        with self.assertRaisesRegex(ValueError, 'duplicate conflict'):
            gate.parse_requirements(text)
        unconstrained = ('| Named test | File |\n|---|---|\n'
                         '| test_a | sup/tests/a.py |\n| test_a | |\n')
        with self.assertRaisesRegex(ValueError, 'duplicate conflict'):
            gate.parse_requirements(unconstrained)
        mixed_existing = ('| Named test |\n|---|\n'
                          '| existing: test_a |\n| test_a |\n')
        with self.assertRaisesRegex(ValueError, 'duplicate conflict'):
            gate.parse_requirements(mixed_existing)

    def test_identical_duplicate_rows_collapse(self):
        result = gate.parse_requirements(
            '| Named test |\n|---|\n| test_a |\n| test_a |\n')
        self.assertEqual(len(result['requirements']), 1)

    def test_rejects_invalid_names_and_file_paths(self):
        for name in ('test_a, test_b', 'test_a()', 'test_a[param]', 'helper', 'test_a extra'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.parse('Named test', [(name, '')])
        for path in ('../sup/tests/a.py', '/sup/tests/a.py', 'sup/tests/../a.py',
                     'sup/tests\\a.py', 'sup/tests/a.txt'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.parse('Named test', [('test_a', path)])


class NamedTestDefinitions(unittest.TestCase):
    def definitions(self, source):
        classes = gate._class_index({'sup/tests/test_sample.py': source})
        return {(k.split('.')[-1], name) for k in classes for name in gate._test_definitions(classes, k) or {}}

    def test_unittest_testcase_class_without_test_prefix_defines_test(self):
        found = self.definitions(
            'import unittest\n'
            'class Suite(unittest.TestCase):\n    def test_value(self): pass\n')
        self.assertIn(('Suite', 'test_value'), found)

    def test_diamond_uses_c3_method_precedence(self):
        sources = {
            'sup/tests/test_sample.py': (
                'import unittest\nfrom .base import Base\nfrom .right import Right\n'
                'class Left(Base):\n    pass\n'
                'class Case(Left, Right, unittest.TestCase):\n    pass\n'),
            'sup/tests/base.py': 'class Base:\n    def test_value(self):\n        pass\n',
            'sup/tests/right.py': (
                'from .base import Base\nclass Right(Base):\n'
                '    def test_value(self):\n        pass\n'),
        }
        methods = gate._test_definitions(gate._class_index(sources), 'sup.tests.test_sample.Case')
        self.assertEqual(methods['test_value'], 'sup/tests/right.py')

    def test_comments_strings_and_nested_functions_do_not_define_tests(self):
        source = ('# def test_value(self): pass\n'
                  'text = "def test_value(self): pass"\n'
                  'import unittest\nclass Case(unittest.TestCase):\n    def helper(self):\n'
                  '        def test_value(self): pass\n')
        self.assertNotIn(('Case', 'test_value'), self.definitions(source))

    def test_module_functions_and_runtime_generated_methods_do_not_count(self):
        source = ('import unittest\ndef test_value(): pass\n'
                  'class Case(unittest.TestCase): pass\n'
                  'setattr(Case, "test_value", f)\n')
        self.assertEqual(self.definitions(source), set())

    def test_class_without_base_does_not_define_test(self):
        self.assertEqual(self.definitions('class Case:\n    def test_value(self): pass\n'), set())

    def test_repository_mixin_method_resolves_as_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            issue = Path(directory) / 'issue.md'
            issue.write_text(
                '| Named test |\n|---|\n'
                '| existing: ProducerTests.test_debate_round_two_agrees |\n',
                encoding='utf-8')
            result = gate.check(ROOT, 'HEAD', 'HEAD', issue)
        self.assertEqual(result['state'], 'pass')
        self.assertEqual(result['matching_definitions'][0]['files'],
                         ['sup/tests/test_agreement_producer.py'])

    def test_transitive_mixin_import_resolves(self):
        report = NamedTestIntegration().candidate(
            {}, {
                'sup/tests/test_sample.py': (
                    'import unittest\nfrom sup.tests.support import MiddleMethods\n'
                    'class SampleTests(MiddleMethods, unittest.TestCase):\n'
                    '    pass\n'),
                'sup/tests/support/__init__.py': (
                    'from .mixins.leaf import LeafMethods\n'
                    'class MiddleMethods(LeafMethods):\n'
                    '    pass\n'),
                'sup/tests/support/mixins/leaf.py': (
                    'class LeafMethods:\n'
                    '    def test_transitive(self):\n'
                    '        pass\n'),
            },
            '| Named test |\n|---|\n| SampleTests.test_transitive |\n')
        self.assertEqual(report['state'], 'pass')

    def test_unresolved_and_outside_mixins_do_not_satisfy(self):
        cases = (
            ('from sup.tests.support.missing import MissingMethods\n',
             'MissingMethods'),
            ('from outside_package import ExternalMethods\n',
             'ExternalMethods'),
        )
        for statement, base in cases:
            with self.subTest(base=base):
                report = NamedTestIntegration().candidate(
                    {}, {'sup/tests/test_sample.py': (
                        'import unittest\n' + statement +
                        f'class SampleTests({base}, unittest.TestCase):\n'
                        '    pass\n')},
                    '| Named test |\n|---|\n| SampleTests.test_unavailable |\n')
                self.assertEqual(report['state'], 'refuse')

    def test_non_testcase_class_tree_does_not_satisfy(self):
        report = NamedTestIntegration().candidate(
            {}, {'sup/tests/test_sample.py': (
                'class BaseMethods:\n'
                '    def test_value(self):\n'
                '        pass\n'
                'class SampleTests(BaseMethods):\n'
                '    pass\n')},
            '| Named test |\n|---|\n| SampleTests.test_value |\n')
        self.assertEqual(report['state'], 'refuse')

    def test_mixin_cycle_is_refused_cleanly(self):
        report = NamedTestIntegration().candidate(
            {}, {'sup/tests/test_sample.py': (
                'import unittest\n'
                'class FirstMethods(SecondMethods):\n'
                '    pass\n'
                'class SecondMethods(FirstMethods):\n'
                '    def test_cycle(self):\n'
                '        pass\n'
                'class SampleTests(FirstMethods, unittest.TestCase):\n'
                '    pass\n')},
            '| Named test |\n|---|\n| SampleTests.test_cycle |\n')
        self.assertEqual(report['state'], 'refuse')


class NamedTestProfile(unittest.TestCase):
    def test_named_test_gate_is_opt_in_and_profile_value_is_validated(self):
        required = {
            'PILOT_PROFILE_NAME': 'x', 'PILOT_PRODUCT_REPO': 'o/r',
            'PILOT_PRODUCT_DIR': '/p', 'PILOT_HOME': '/h',
            'PILOT_STATE_DIR': '/s', 'PILOT_LOG_FILE': '/l',
        }
        base = '\n'.join(f'{key}={value}' for key, value in required.items())
        self.assertNotIn('PILOT_REQUIRE_NAMED_TESTS', profile.parse(base, 'x'))
        for value in ('0', '1'):
            values = profile.parse(base + f'\nPILOT_REQUIRE_NAMED_TESTS={value}', 'x')
            self.assertEqual(values['PILOT_REQUIRE_NAMED_TESTS'], value)
        for value in ('', '2', 'true'):
            with self.subTest(value=value), self.assertRaises(profile.ProfileError):
                profile.parse(base + f'\nPILOT_REQUIRE_NAMED_TESTS={value}', 'x')
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'x.env').write_text(base, encoding='utf-8')
            output = io.StringIO()
            with mock.patch.object(profile, 'profile_dir', return_value=Path(directory)):
                with redirect_stdout(output):
                    self.assertEqual(profile.main(['pilot_profile.py', 'x']), 0)
            self.assertIn('PILOT_REQUIRE_NAMED_TESTS=0', output.getvalue())


class NamedTestIntegration(unittest.TestCase):
    def candidate(self, base_files, candidate_files, issue, deleted=()):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = r'''
import os
import subprocess
import sys
from pathlib import Path
root = Path(sys.argv[1])
base = eval(sys.argv[2])
candidate = eval(sys.argv[3])
deleted = eval(sys.argv[4])
def git(*args):
    return subprocess.run(['git', *args], cwd=root, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, timeout=10).stdout.strip()
git('init', '-q')
git('config', 'user.name', 'test')
git('config', 'user.email', 'test@example.invalid')
for path, text in base.items():
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
if not base:
    (root / 'README').write_text('fixture\n', encoding='utf-8')
git('add', '.')
git('commit', '-qm', 'base')
base_sha = git('rev-parse', 'HEAD')
for path, text in candidate.items():
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding='utf-8')
for path in deleted:
    (root / path).unlink()
git('add', '-A')
git('commit', '-qm', 'candidate')
print(base_sha)
print(git('rev-parse', 'HEAD'))
'''
            completed = subprocess.run(
                [sys.executable, '-c', script, directory, repr(base_files),
                 repr(candidate_files), repr(deleted)],
                check=True, capture_output=True, text=True, timeout=30)
            base_sha, candidate_sha = completed.stdout.splitlines()
            issue_path = root / 'issue.md'
            issue_path.write_text(issue, encoding='utf-8')
            report = gate.check(root, base_sha, candidate_sha, issue_path)
            return report

    def required_imports_fixture(self, named_tests):
        directory = tempfile.TemporaryDirectory()
        root = Path(directory.name)

        def git(*args):
            return subprocess.run(['git', *args], cwd=root, check=True,
                                  capture_output=True, text=True, timeout=10).stdout.strip()

        git('init', '-q')
        git('config', 'user.name', 'test')
        git('config', 'user.email', 'test@example.invalid')
        (root / 'README').write_text('fixture\n', encoding='utf-8')
        git('add', '.')
        git('commit', '-qm', 'base')
        base = git('rev-parse', 'HEAD')
        test_file = root / 'sup' / 'tests' / 'sample.py'
        test_file.parent.mkdir(parents=True)
        test_file.write_text('class Sample:\n    pass\n', encoding='utf-8')
        git('add', '.')
        git('commit', '-qm', 'candidate')
        candidate = git('rev-parse', 'HEAD')
        changed = root / 'changed-files'
        changed.write_bytes(b'sup/tests/test_sample.py\0')
        run = root / 'run'
        run.mkdir()
        (run / 'issue.md').write_text(named_tests, encoding='utf-8')
        return directory, root, base, candidate, changed, run

    def run_required_imports(self, root, base, candidate, changed):
        return admission.admission_action([
            'tooling_admission.py', 'admission', 'required-imports',
            str(root), base, candidate, str(changed),
        ])

    def test_required_imports_refuses_missing_named_test(self):
        fixture = self.required_imports_fixture(
            '| Named test |\n|---|\n| test_missing |\n')
        directory, root, base, candidate, changed, run = fixture
        self.addCleanup(directory.cleanup)
        output = io.StringIO()
        env = {'RUN': str(run), 'CAP_BASE': base,
               'PILOT_REQUIRE_NAMED_TESTS': '1'}
        with mock.patch.dict(os.environ, env, clear=False):
            with redirect_stdout(output), mock.patch('sys.stderr', new_callable=io.StringIO) as error:
                result = self.run_required_imports(root, base, candidate, changed)
        self.assertEqual(result, 1)
        self.assertIn('test_missing', error.getvalue())
        feedback = (run / 'named-test-feedback.md').read_text(encoding='utf-8')
        self.assertIn('test_missing', feedback)

    def test_required_imports_disabled_by_default(self):
        fixture = self.required_imports_fixture(
            '| Named test |\n|---|\n| test_missing |\n')
        directory, root, base, candidate, changed, run = fixture
        self.addCleanup(directory.cleanup)
        for value in (None, '0'):
            env = {'RUN': str(run), 'CAP_BASE': base}
            if value is not None:
                env['PILOT_REQUIRE_NAMED_TESTS'] = value
            with self.subTest(value=value), mock.patch.dict(os.environ, env, clear=False):
                if value is None:
                    os.environ.pop('PILOT_REQUIRE_NAMED_TESTS', None)
                with mock.patch('sys.stderr', new_callable=io.StringIO) as error:
                    result = self.run_required_imports(root, base, candidate, changed)
                self.assertEqual(result, 0)
                self.assertIn('named_test_gate_disabled', error.getvalue())

    def test_no_named_test_table_status_is_logged(self):
        with tempfile.TemporaryDirectory() as directory:
            report = {'state': 'pass', 'source_table_status': 'no_named_test_table',
                      'requirements': [], 'matching_definitions': [], 'missing': []}
            with mock.patch.dict(os.environ, {'RUN': directory}, clear=False):
                with mock.patch('sys.stderr', new_callable=io.StringIO) as error:
                    admission._write_named_test_result(report)
            self.assertIn('no_named_test_table', error.getvalue())

    def test_check_malformed_table_refuses_closed(self):
        malformed = (
            '| Named test |\n|---|\n| test_a | test_b |\n',
            '| Named test | Note |\n|---|---|\n| test_a |\n',
        )
        for issue in malformed:
            with self.subTest(issue=issue):
                with tempfile.TemporaryDirectory() as directory:
                    issue_path = Path(directory) / 'issue.md'
                    issue_path.write_text(issue, encoding='utf-8')
                    report = gate.check(directory, 'base', 'candidate', issue_path)
                self.assertEqual(report['state'], 'refuse')
                self.assertIn('malformed rows', report['refusal_reason'])

    def test_utf8_bom_does_not_turn_valid_test_into_syntax_error(self):
        report = self.candidate(
            {}, {'sup/tests/test_a.py': (
                '\ufeffimport unittest\n'
                'class Case(unittest.TestCase):\n    def test_value(self): pass\n')},
            '| Named test |\n|---|\n| test_value |\n')
        self.assertEqual(report['state'], 'pass')

    def test_expected_file_restricts_definition(self):
        report = self.candidate(
            {}, {'sup/tests/test_other.py': (
                'import unittest\n'
                'class Case(unittest.TestCase):\n    def test_value(self): pass\n')},
            '| Named test | Test file |\n|---|---|\n| test_value | sup/tests/test_expected.py |\n')
        self.assertEqual(report['missing'][0]['name'], 'test_value')

    def test_unchanged_test_does_not_satisfy_requirement(self):
        report = self.candidate(
            {'sup/tests/test_old.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_value(self): pass\n')},
            {'sup/tests/test_new.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_other(self): pass\n')},
            '| Named test |\n|---|\n| test_value |\n')
        self.assertEqual(report['missing'][0]['name'], 'test_value')

    def test_existing_requirement_accepts_unchanged_test(self):
        report = self.candidate(
            {'sup/tests/test_old.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_value(self): pass\n')},
            {'sup/tests/test_new.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_other(self): pass\n')},
            '| Named test |\n|---|\n| existing: test_value |\n')
        self.assertEqual(report['state'], 'pass')

    def test_renamed_or_removed_test_remains_missing(self):
        report = self.candidate(
            {}, {'sup/tests/test_new.py': (
                'import unittest\n'
                'class Case(unittest.TestCase):\n    def test_renamed(self): pass\n')},
            '| Named test |\n|---|\n| test_old |\n')
        self.assertEqual(report['missing'][0]['name'], 'test_old')

    def test_deleted_test_does_not_satisfy_requirement(self):
        report = self.candidate(
            {'sup/tests/test_old.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_old(self): pass\n')}, {},
            '| Named test |\n|---|\n| test_old |\n', deleted=('sup/tests/test_old.py',))
        self.assertEqual(report['missing'][0]['name'], 'test_old')

    def test_syntax_error_in_changed_test_refuses(self):
        report = self.candidate({}, {'sup/tests/test_new.py': 'class Case(:\n'},
                                '| Named test |\n|---|\n| test_value |\n')
        self.assertIn('syntax error sup/tests/test_new.py', report['refusal_reason'])

    def test_repair_round_uses_merge_base_not_repair_head(self):
        report = self.candidate(
            {'sup/tests/test_old.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_value(self): pass\n')},
            {'sup/tests/test_old.py': (
                'import unittest\nclass Case(unittest.TestCase):\n'
                '    def test_value(self): pass\n'),
             'sup/tests/test_new.py': (
                 'import unittest\nclass Case(unittest.TestCase):\n'
                 '    def test_other(self): pass\n')},
            '| Named test |\n|---|\n| test_other |\n')
        self.assertEqual(report['state'], 'pass')
        source = (ENGINE / 'tooling-pilot.sh').read_text(encoding='utf-8')
        self.assertIn('export GIT_NO_REPLACE_OBJECTS=1 RUN CAP_BASE', source)
        self.assertIn('admission required-imports "$PWD" "$BASE" "$CHECKED_TREE"', source)
        admission_source = (ENGINE / 'tooling_admission.py').read_text(encoding='utf-8')
        self.assertIn("gate.check(args[0], os.environ['CAP_BASE']", admission_source)

    def test_publish_refuses_missing_named_test_before_create(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            body = root / 'pr-body.md'
            plan = root / 'plan.json'
            body.write_text('Draft body\n', encoding='utf-8')
            plan.write_text('{"library_admission":["none | no generic logic is added"]}',
                            encoding='utf-8')
            env = {'REPO': 'owner/repo', 'BRANCH': 'pilot/issue-1', 'TITLE': 'T',
                   'ISSUE': '1', 'RUN': directory, 'CAP_BASE': 'base',
                   'PUSH_COMMIT': 'candidate', 'PILOT_REQUIRE_NAMED_TESTS': '1'}
            (root / 'issue.md').write_text(
                '| Named test |\n|---|\n| test_missing |\n', encoding='utf-8')
            report = {'state': 'refuse', 'source_table_status': 'named_test_table',
                      'requirements': [{'name': 'test_missing', 'existing': False, 'file': None}],
                      'matching_definitions': [],
                      'missing': [{'name': 'test_missing', 'existing': False, 'file': None}]}
            called = []
            class FakeGate:
                def check(self, *args):
                    return report
            with mock.patch.dict(os.environ, env, clear=False):
                with mock.patch.object(admission, '_named_test_gate', return_value=FakeGate()):
                    with mock.patch.object(admission.subprocess, 'run',
                                           side_effect=lambda *args, **kwargs: called.append(args)):
                        with self.assertRaisesRegex(ValueError, 'test_missing'):
                            admission.admission_action(
                                ['tooling_admission.py', 'admission', 'publish', str(body), str(plan)])
            self.assertFalse(called)
            self.assertIn('test_missing', (root / 'named-test-feedback.md').read_text())

    def test_refusal_returns_all_missing_names_to_writer(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            body = root / 'pr-body.md'
            plan = root / 'plan.json'
            body.write_text('Draft body\n', encoding='utf-8')
            plan.write_text('{"library_admission":["none | no generic logic is added"]}',
                            encoding='utf-8')
            (root / 'issue.md').write_text('issue', encoding='utf-8')
            env = {'REPO': 'owner/repo', 'BRANCH': 'pilot/issue-1', 'TITLE': 'T',
                   'ISSUE': '1', 'RUN': directory, 'CAP_BASE': 'base',
                   'PUSH_COMMIT': 'candidate', 'PILOT_REQUIRE_NAMED_TESTS': '1'}
            missing = [{'name': 'test_first', 'existing': False, 'file': None},
                       {'name': 'test_second', 'existing': False, 'file': 'sup/tests/a.py'}]
            report = {'state': 'refuse', 'source_table_status': 'named_test_table',
                      'requirements': missing, 'matching_definitions': [], 'missing': missing}
            class FakeGate:
                def check(self, *args):
                    return report
            with mock.patch.dict(os.environ, env, clear=False):
                with mock.patch.object(admission, '_named_test_gate', return_value=FakeGate()):
                    with mock.patch.object(admission.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, 'test_first.*test_second'):
                            admission.admission_action(
                                ['tooling_admission.py', 'admission', 'publish', str(body), str(plan)])
            self.assertFalse(run.called)
            feedback = (root / 'named-test-feedback.md').read_text(encoding='utf-8')
            self.assertIn('test_first', feedback)
            self.assertIn('test_second (expected file: sup/tests/a.py)', feedback)

    def test_publish_disabled_records_stable_reason(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / 'named-test-report.json'
            with mock.patch.dict(os.environ, {'RUN': directory}, clear=False):
                os.environ.pop('PILOT_REQUIRE_NAMED_TESTS', None)
                admission._publish_named_test_check()
            self.assertIn('named_test_gate_disabled', report_path.read_text())

    def test_shell_orders_gate_before_push_and_publish(self):
        source = (ENGINE / 'tooling-pilot.sh').read_text(encoding='utf-8')
        gate_call = source.index('admission required-imports')
        commit_call = source.index('hgit commit-tree')
        push_call = source.index('hgit push -q -u origin')
        publish_call = source.index('PR_URL=$(admission publish')
        self.assertLess(gate_call, commit_call)
        self.assertLess(gate_call, push_call)
        admission_source = (ENGINE / 'tooling_admission.py').read_text(encoding='utf-8')
        check_call = admission_source.index(
            '_publish_named_test_check(run_dir)\n        result = subprocess.run(')
        create_call = admission_source.index("'gh', 'pr', 'create'")
        self.assertLess(create_call, check_call)
        self.assertIn('export GIT_NO_REPLACE_OBJECTS=1 RUN CAP_BASE', source)
        self.assertIn('export REPO BRANCH TITLE ISSUE LIB_LABEL CAP_BASE PUSH_COMMIT RUN', source)

if __name__ == '__main__':
    unittest.main()
