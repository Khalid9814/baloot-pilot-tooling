import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup.tests.test_ci_test_scope import ScopeFixture, SELECTOR, REPO


class ScopeErrorTests(ScopeFixture):
    def test_MUTATION_SELECTOR_ERROR_GREEN(self):
        self.write('sup/ci/test-scope.json', '{broken')
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')
        self.assertIn('"modules": []', result.stderr)

    def test_duplicate_or_missing_core_fails_red(self):
        self.write('sup/ci/test-scope.json', json.dumps({'core': ['test_core.py', 'test_core.py']}))
        self.assertNotEqual(self.select().returncode, 0)
        self.write('sup/ci/test-scope.json', json.dumps({'core': ['test_missing.py']}))
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')

    def test_stdlib_config_shape_and_module_regex_fail_closed(self):
        for config in (
                {'core': ['test_core.py', 'test_core.py'], 'high_risk': [], 'import_depth': 1},
                {'core': [['test_core.py']], 'high_risk': [], 'import_depth': 1},
                {'core': ['../test_core.py'], 'high_risk': [], 'import_depth': 1},
                {'core': ['test_core.py'], 'high_risk': [''], 'import_depth': 1},
                {'core': ['test_core.py'], 'high_risk': [], 'import_depth': True}):
            self.write('sup/ci/test-scope.json', json.dumps(config))
            result = self.select()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')

    def test_import_roots_are_tied_to_runner_sys_path_inserts(self):
        runner = '\n'.join((
            'import sys',
            'ROOT = None',
            "IMPORT_ROOTS = ['', 'sup', 'sup/tests']",
            'sys.path.insert(0, str(ROOT))',
            "sys.path.insert(0, str(ROOT / 'sup'))",
            "sys.path.insert(0, str(ROOT / 'other'))",
            '',
        ))
        self.write('sup/ci/run_unittests.py', runner)
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('actual sys.path inserts', result.stderr)

    def test_import_target_ambiguity_fails_red(self):
        self.write('alpha.py', 'VALUE=1\n')
        self.write('sup/alpha.py', 'VALUE=1\n')
        self.write('sup/beta.py', 'import alpha\n')
        self.commit('ambiguous import')
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ambiguous repository import', result.stderr)

    def test_absent_repository_import_target_fails_red(self):
        self.write('sup/beta.py', 'import sup.alpha.absent\n')
        self.commit('absent repository import')
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('absent repository import target', result.stderr)

    def test_selection_runner_requires_private_test_only_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            runner = root/'sup/ci/run_unittests.py'
            runner.parent.mkdir(parents=True)
            runner.write_text((REPO/'sup/ci/run_unittests.py').read_text())
            tests = root/'sup/tests'
            tests.mkdir(parents=True)
            test_source = '\n'.join((
                'import unittest',
                '',
                'class T(unittest.TestCase):',
                '    def test_ok(self):',
                '        pass',
                '',
            ))
            (tests / 'test_one.py').write_text(test_source)
            (tests/'e2e').mkdir()
            (tests/'e2e/smoke.py').write_text('# fixture\n')
            selection = root/'.pilot-test-selection.json'
            selection.write_text(json.dumps({'modules': ['test_one.py', 'e2e/smoke.py']}))
            selection.chmod(0o600)
            passed = subprocess.run(['python3', '-B', str(runner), '--selection-file', str(selection)],
                                    capture_output=True, text=True)
            self.assertEqual(passed.returncode, 0, passed.stderr)
            self.assertIn('Ran 1 test', passed.stderr)
            default = subprocess.run(['python3', '-B', str(runner)], capture_output=True, text=True)
            self.assertEqual(default.returncode, 0, default.stderr)
            self.assertIn('Ran 1 test', default.stderr)
            selection.chmod(0o644)
            refused = subprocess.run(['python3', '-B', str(runner), '--selection-file', str(selection)],
                                     capture_output=True, text=True)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn('mode-0600', refused.stderr)
            selection.write_text(json.dumps({'modules': ['e2e/smoke.py']}))
            selection.chmod(0o600)
            empty = subprocess.run(['python3', '-B', str(runner), '--selection-file', str(selection)],
                                   capture_output=True, text=True)
            self.assertNotEqual(empty.returncode, 0)
            self.assertIn('no unittest modules', empty.stderr)

    def test_wrappers_preserve_full_default_and_isolation_exposes_tree_read_only(self):
        selftest = (REPO/'sup/selftest.sh').read_text()
        enforcement = (REPO/'sup/enforcement-selftest.sh').read_text()
        isolated = (REPO/'sup/test-isolated.sh').read_text()
        self.assertIn('if [ -f "$PILOT_TREE/.pilot-test-selection.json" ]', selftest)
        self.assertIn('exec python3 "$PILOT_TREE/sup/ci/run_unittests.py"', enforcement)
        self.assertIn('--selection-file "$PILOT_TEST_SELECTION_FILE"', enforcement)
        self.assertIn('--ro-bind / / --tmpfs /tmp --ro-bind "$A" "$A"', isolated)


if __name__ == '__main__':
    unittest.main()
