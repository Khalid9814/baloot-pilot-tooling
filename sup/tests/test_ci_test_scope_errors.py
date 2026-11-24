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

    def test_import_target_uses_modulefinder_runner_path_order(self):
        self.write('alpha.py', 'VALUE=1\n')
        self.write('sup/alpha.py', 'VALUE=1\n')
        self.write('sup/beta.py', 'import alpha\n')
        self.write('sup/tests/test_beta_path_order.py', 'import sup.beta\n')
        self.commit('ambiguous import')
        result = self.select()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('test_beta_path_order.py', json.loads(result.stdout)['modules'])

    def test_absent_repository_import_target_fails_red(self):
        self.write('sup/beta.py', 'import sup.alpha.absent\n')
        self.write('sup/tests/test_beta_missing.py', 'import sup.beta\n')
        self.commit('absent repository import')
        result = self.select()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('absent repository import target', result.stderr)







if __name__ == '__main__':
    unittest.main()
