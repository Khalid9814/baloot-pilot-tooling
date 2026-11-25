"""Tests for the low-cost change-scoped unittest selector."""
# LIBRARY_ADMISSION: fixture git commands | subprocess@Python 3.12 | subprocess.run |
#   Python 3.12 Library Reference subprocess, checked 2026-11-24 | sup/tests/test_ci_test_scope.py
# LIBRARY_ADMISSION: selector responses | json@Python 3.12 | json.dumps, json.loads |
#   Python 3.12 Library Reference json, checked 2026-11-24 | sup/tests/test_ci_test_scope.py
# LIBRARY_ADMISSION: temporary fixtures | tempfile@Python 3.12, pathlib@Python 3.12 | TemporaryDirectory, Path |
#   Python 3.12 Library Reference tempfile and pathlib, checked 2026-11-24 | sup/tests/test_ci_test_scope.py
import contextlib
import io
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT
SELECTOR = ROOT/'sup/ci/select_tests.py'
RUNNER_PATH = ROOT/'sup/ci/run_unittests.py'
SPEC = importlib.util.spec_from_file_location('scope_selector', SELECTOR)
SCOPE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCOPE)
RUNNER_SPEC = importlib.util.spec_from_file_location('scope_runner', RUNNER_PATH)
RUNNER = importlib.util.module_from_spec(RUNNER_SPEC)
RUNNER_SPEC.loader.exec_module(RUNNER)


class ScopeFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Scope fixture')
        self.git('config', 'user.email', 'scope@example.invalid')
        self.write('sup/tests/support/__init__.py', '')
        self.write('sup/tests/test_import.py',
                   'import unittest\nimport app.feature\nimport support.fixture_data\n'
                   'class T(unittest.TestCase):\n    pass\n')
        self.write('sup/tests/test_literal.py',
                   "import unittest\nPATH = 'sup/app/literal.py'\n"
                   "RULES = 'rules/standing-lessons.md'\n")
        self.write('sup/tests/test_plain.py', 'import unittest\n')
        self.write('sup/tests/support/fixture_data.py', 'VALUE = 1\n')
        self.write('sup/app/__init__.py', '')
        self.write('sup/app/feature.py',
                   "from . import helper\nREFERENCE = 'sup/app/indirect.py'\n")
        self.write('sup/app/helper.py', 'VALUE = 1\n')
        self.write('sup/app/literal.py', 'VALUE = 1\n')
        self.write('sup/app/indirect.py', 'VALUE = 1\n')
        self.write('sup/app/unused.py', 'VALUE = 0\n')
        self.write('rules/standing-lessons.md', 'standing rules\n')
        self.base = self.commit('fixture base')

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.root), *args], check=True,
                              text=True, capture_output=True).stdout.strip()

    def write(self, name, body):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def changed(self, edits, deleted=()):
        for name, body in edits.items():
            self.write(name, body)
        for name in deleted:
            (self.root/name).unlink()
        return self.commit('fixture change')

    def select(self, head, module=SCOPE):
        return module.select(self.root, self.base, head)

    def assert_full(self, result):
        self.assertTrue(result['all'], result)

    def assert_scoped(self, result, expected):
        self.assertFalse(result['all'], result)
        self.assertEqual(set(result['modules']), set(expected))

    def test_import_literal_self_and_full_run_rules(self):
        head = self.changed({'sup/app/helper.py': 'VALUE = 2\n'})
        self.assert_scoped(self.select(head), {'test_import'})

        self.base = head
        head = self.changed({'sup/app/literal.py': 'VALUE = 2\n'})
        self.assert_scoped(self.select(head), {'test_literal'})

        self.base = head
        head = self.changed({'sup/app/indirect.py': 'VALUE = 2\n'})
        self.assert_scoped(self.select(head), {'test_import'})

        self.base = head
        head = self.changed({'sup/tests/test_plain.py': 'import unittest\nVALUE=2\n'})
        self.assert_scoped(self.select(head), {'test_plain'})

        for path in ('sup/tests/support/helper.py', 'sup/ci/tool.py',
                     '.github/workflows/check.yml',
                     'sup/app/source-extraction.json'):
            self.base = head
            head = self.changed({path: 'VALUE = 3\n'})
            self.assert_full(self.select(head))

        self.base = head
        head = self.changed({'sup/app/new.py': 'VALUE = 1\n'})
        self.assert_full(self.select(head))

        self.base = head
        head = self.changed({'sup/app/unused.py': 'VALUE = 1\n'})
        self.assert_full(self.select(head))

        self.base = head
        head = self.changed({}, deleted=('sup/app/unused.py',))
        self.assert_full(self.select(head))

        self.base = head
        head = self.changed({'docs/notes.md': 'updated\n'})
        result = self.select(head)
        self.assertFalse(result['all'], result)
        self.assertEqual(result['modules'], [])

    def test_markdown_fixture_selects_all(self):
        head = self.changed({'sup/tests/fixture.md': 'fixture notes\n'})
        self.assert_full(self.select(head))

    def test_referenced_operational_markdown_selects_referencing_test(self):
        head = self.changed({'rules/standing-lessons.md': 'updated rules\n'})
        self.assert_scoped(self.select(head), {'test_literal'})

    def test_each_changed_path_needs_its_own_test_reference(self):
        head = self.changed({
            'sup/app/literal.py': 'VALUE = 2\n',
            'sup/app/unused.py': 'VALUE = 1\n',
        })
        self.assert_full(self.select(head))

    def test_git_failure_runs_all(self):
        result = SCOPE.select(self.root, 'missing-base', 'HEAD')
        self.assert_full(result)
        self.assertIn('analysis error', result['reason'])


class ScopeMutations(unittest.TestCase):
    def setUp(self):
        self.fixture = ScopeFixture(methodName='runTest')
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def mutant(self, replacement):
        source = SELECTOR.read_text()
        mutated = source.replace(*replacement, 1)
        self.assertNotEqual(source, mutated, replacement[0])
        path = self.fixture.root/'mutant_selector.py'
        path.write_text(mutated)
        spec = importlib.util.spec_from_file_location('scope_mutant', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_drop_census_mutation_is_detected(self):
        head = self.fixture.changed({'sup/app/helper.py': 'VALUE = 2\n'})
        mutant = self.mutant(('for path in loaded:', 'for path in ():'))
        result = self.fixture.select(head, mutant)
        with self.assertRaises(AssertionError):
            self.fixture.assert_scoped(result, {'test_import'})
        self.fixture.assert_scoped(self.fixture.select(head), {'test_import'})

    def test_ignore_new_file_mutation_is_detected(self):
        head = self.fixture.changed({'sup/tests/test_new.py': 'import unittest\n'})
        mutant = self.mutant(('if before != after:', 'if False and before != after:'))
        with self.assertRaises(AssertionError):
            self.fixture.assert_full(self.fixture.select(head, mutant))
        self.fixture.assert_full(self.fixture.select(head))

    def test_swallow_error_mutation_is_detected(self):
        head = self.fixture.changed({'sup/app/helper.py': 'VALUE = 2\n'})
        mutant = self.mutant(("return {'all': True, 'modules': modules,\n                'reason': f'analysis error:",
                              "return {'all': False, 'modules': modules,\n                'reason': f'analysis error:"))
        with patch.object(mutant, 'census', side_effect=RuntimeError('census failed')):
            with self.assertRaises(AssertionError):
                self.fixture.assert_full(self.fixture.select(head, mutant))
        with patch.object(SCOPE, 'census', side_effect=RuntimeError('census failed')):
            self.fixture.assert_full(self.fixture.select(head))

    def test_fixture_change_not_all_mutation_is_detected(self):
        head = self.fixture.changed({'sup/tests/support/fixture_data.py': 'VALUE = 2\n'})
        mutant = self.mutant(("if path.startswith('sup/tests/') and not (",
                              "if False and path.startswith('sup/tests/') and not ("))
        with self.assertRaises(AssertionError):
            self.fixture.assert_full(self.fixture.select(head, mutant))
        self.fixture.assert_full(self.fixture.select(head))


class RealCheckoutScope(unittest.TestCase):
    def test_plan_live_inputs_selects_current_census_modules(self):
        git_root = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', ROOT)).resolve()
        checkout = subprocess.run(
            ['git', '-C', str(git_root), 'rev-parse', '--show-toplevel'],
            capture_output=True, text=True,
        )
        self.assertEqual(
            checkout.returncode, 0,
            f'Git metadata required at PILOT_SIZE_GIT_ROOT/repository root '
            f'{git_root}: {checkout.stderr.strip()}',
        )
        path = 'sup/' + 'plan_' + 'live_inputs.py'
        result = SCOPE.select_paths(git_root, [path])
        all_modules = {SCOPE.module_name(test_path)
                       for test_path in SCOPE.test_files(git_root)}
        census = SCOPE.census(git_root, SCOPE.test_files(git_root))
        importing_modules = {
            module for module, loaded in census.items()
            if path in loaded
        }
        selected = set(result['modules'])

        self.assertFalse(result['all'], result)
        self.assertTrue(selected, result)
        self.assertLess(selected, all_modules, result)
        self.assertTrue(selected.intersection(importing_modules),
                        (result['modules'], importing_modules))


class ShardedRunner(unittest.TestCase):
    def test_runner_library_admissions_cover_json_and_subprocess(self):
        source_lines = RUNNER_PATH.read_text().splitlines()
        admissions = [line for line in source_lines
                      if 'LIBRARY_ADMISSION:' in line]
        self.assertTrue(any('subprocess@Python 3.12' in line
                            for line in admissions))
        self.assertTrue(any('json@Python 3.12' in line for line in admissions))
        self.assertIn(
            '#   Python 3.12 subprocess documentation (2026-11-24) | '
            'sup/ci/run_unittests.py', source_lines)
        self.assertIn(
            '#   Python 3.12 json documentation (2026-11-24) | '
            'sup/ci/run_unittests.py', source_lines)

    def test_scoped_modules_distribute_across_more_shards_than_modules(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tests = root/'sup/tests'
            tests.mkdir(parents=True)
            (root/'sup/__init__.py').write_text('')
            (tests/'__init__.py').write_text('')
            marker = root/'ran.txt'
            for name in ('test_alpha', 'test_beta'):
                source = (
                    'from pathlib import Path\n'
                    'import unittest\n'
                    'class T(unittest.TestCase):\n'
                    '    def test_run(self):\n'
                    f'        with Path({str(marker)!r}).open("a") as output:\n'
                    f'            output.write({name!r} + "\\n")\n'
                )
                (tests/f'{name}.py').write_text(source)
            selector_result = subprocess.CompletedProcess(
                args=[], returncode=0,
                stdout=json.dumps({
                    'all': False,
                    'modules': ['test_alpha', 'test_beta'],
                    'reason': 'temporary two-module scope',
                }), stderr='')
            output = io.StringIO()
            results = []
            with patch.object(RUNNER, 'ROOT', root):
                with patch.object(RUNNER, 'TEST_ROOT', tests):
                    with patch.object(sys, 'path', [str(root), *sys.path]):
                        with patch.object(RUNNER.subprocess, 'run',
                                          return_value=selector_result):
                            for index in range(1, 5):
                                for name in ('test_alpha', 'test_beta'):
                                    sys.modules.pop(name, None)
                                sys.modules.pop('sup.tests', None)
                                sys.modules.pop('sup', None)
                                environment = {
                                    'PILOT_TEST_SHARD': f'{index}/4',
                                    'TRUSTED_PR_BASE': 'fixture-base',
                                }
                                with patch.dict(
                                        'os.environ', environment, clear=True):
                                    with patch.object(
                                            RUNNER.unittest, 'defaultTestLoader',
                                            unittest.TestLoader()):
                                        with contextlib.redirect_stdout(output):
                                            results.append(RUNNER.main())
            self.assertEqual(results, [0, 0, 0, 0])
            ran = marker.read_text().splitlines()
            self.assertCountEqual(ran, ['test_alpha', 'test_beta'])
            self.assertEqual(len(ran), 2)
            self.assertEqual(output.getvalue().count('modules=0'), 2)

    def test_unscoped_run_refuses_fewer_modules_than_shards(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            modules = []
            for name in ('test_alpha', 'test_beta'):
                module_path = root/f'{name}.py'
                module_path.write_text('')
                module = types.ModuleType(name)
                module.__file__ = str(module_path)
                sys.modules[name] = module
                case = type('T', (unittest.TestCase,), {
                    '__module__': name,
                    'test_run': lambda self: None,
                })
                modules.append(case('test_run'))
            loader = unittest.TestLoader()
            with patch.object(RUNNER, 'ROOT', root):
                with patch.object(RUNNER, 'TEST_ROOT', root):
                    with patch.object(RUNNER.unittest, 'defaultTestLoader', loader):
                        suite = unittest.TestSuite(modules)
                        with patch.object(loader, 'discover', return_value=suite):
                            environment = {
                                'PILOT_TEST_SCOPE': 'full',
                                'PILOT_TEST_SHARD': '1/4',
                            }
                            with patch.dict('os.environ', environment, clear=True):
                                self.assertEqual(RUNNER.main(), 2)
            for name in ('test_alpha', 'test_beta'):
                sys.modules.pop(name, None)


if __name__ == '__main__':
    unittest.main()
