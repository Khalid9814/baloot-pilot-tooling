import json
from pathlib import Path
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[2]
SELECTOR = REPO/'sup/ci/select_tests.py'


class ScopeFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Scope fixture')
        self.git('config', 'user.email', 'scope@example.invalid')
        self.write('sup/ci/select_tests.py', SELECTOR.read_text())
        runner = '\n'.join((
            'import sys',
            'ROOT = None',
            "IMPORT_ROOTS = ['', 'sup', 'sup/tests']",
            'sys.path.insert(0, str(ROOT))',
            "sys.path.insert(0, str(ROOT / 'sup'))",
            "sys.path.insert(0, str(ROOT / 'sup/tests'))",
            '',
        ))
        self.write('sup/ci/run_unittests.py', runner)
        self.write('sup/ci/test-scope.json', json.dumps({'core': ['test_core.py', 'e2e/smoke.py'],
            'high_risk': ['sup/checks/**', 'sup/prep/**', 'sup/landing_parts/**', 'sup/cmdlink/**'],
            'import_depth': 'transitive'}))
        self.write('sup/tests/test_core.py', 'import unittest\n')
        self.write('sup/tests/e2e/smoke.py', '# fixture\n')
        self.write('sup/tests/test_direct.py', 'import sup.alpha\n')
        self.write('sup/tests/test_transitive.py', 'from sup import alpha\n')
        self.write('sup/alpha.py', 'import sup.beta\n')
        self.write('sup/beta.py', 'VALUE = 1\n')
        literals = '\n'.join((
            "A = 'sup/data/config.json'",
            "B = 'run.sh'",
            "C = 'docs/readme.md'",
            '',
        ))
        self.write('sup/tests/test_literals.py', literals)
        self.write('sup/tests/test_relative.py', 'from .support import helper\n')
        self.write('sup/tests/support/__init__.py', '')
        self.write('sup/tests/support/helper.py', 'VALUE=1\n')
        self.write('sup/landing_parts/__init__.py', '')
        self.write('sup/landing_parts/x.py', 'VALUE=1\n')
        self.write('sup/tests/test_syspath.py', 'from landing_parts import x\n')
        self.write('sup/checks/reader.py', "CERT='sup/landing_parts/extraction.json'\n")
        self.write(
            'sup/checks/pathreader.py',
            "PATHS = ('x:sup/cmdlink/source.py', 'x:sup/prep/source.py', "
            "'x:sup/checks/source.py')\n",
        )
        self.write('sup/checks/size_inventory.py', 'CERT="certificate_origin+\':sup/cmdlink/extraction.json"\n')
        self.write('sup/landing_parts/extraction.json', '{"items": ["assembly.py"]}\n')
        self.write('sup/cmdlink/extraction.json', '{"items": ["source.py"]}\n')
        self.write('sup/tests/test_reader.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_size_migration_landing.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_landing_extraction.py', "TOKEN='sup/landing_parts/extraction.json'\n")
        self.write('sup/tests/test_landing_extraction_revisions.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_behavior_reason_required.py', 'from sup.checks import reader\n')
        self.write('sup/tests/test_cmdlink_extraction.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_size_revision.py', 'from sup.checks import size_inventory\n')
        self.write('sup/tests/test_pathreader.py', 'from sup.checks import pathreader\n')
        self.base = self.commit('base')

    def tearDown(self):
        self.tmp.cleanup()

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

    def select(self, base=None, extra=()):
        head = self.git('rev-parse', 'HEAD')
        result = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                 '--base', base or self.base, '--head', head,
                                 '--config', str(self.root/'sup/ci/test-scope.json'), *extra],
                                capture_output=True, text=True)
        return result

    def modules(self, base=None):
        result = self.select(base)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)


class ScopeSelectionTests(ScopeFixture):
    def test_shipped_default_import_depth_is_one(self):
        config = json.loads((REPO / 'sup/ci/test-scope.json').read_text())
        self.assertEqual(config['import_depth'], 1)

    def test_direct_transitive_package_relative_and_sys_path_imports(self):
        self.write('sup/beta.py', 'VALUE=2\n')
        self.commit('change beta')
        modules = self.modules()['modules']
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= set(modules))
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(modules))
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/tests/support/helper.py', 'VALUE=2\n')
        self.commit('change relative helper')
        self.assertIn('test_relative.py', self.modules()['modules'])

    def test_MUTATION_SYSPATH_ROOT_DROPPED(self):
        self.write('sup/landing_parts/x.py', 'VALUE=2\n')
        self.commit('change landing part')
        self.assertIn('test_syspath.py', self.modules()['modules'])

    def test_non_python_exact_path_and_basename_literals(self):
        for path, body in (('sup/data/config.json', '{}'), ('run.sh', ':\n'),
                           ('docs/readme.md', '# readme\n')):
            self.write(path, body)
            self.commit('change '+path)
            self.assertIn('test_literals.py', self.modules()['modules'])
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_TRUSTED_DIFF_REPLACED(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        head = self.commit('change alpha')
        result = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                 '--base', self.base, '--head', head, '--config',
                                 str(self.root/'sup/ci/test-scope.json'), '--changed-path', 'unrelated.py'],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        moved = subprocess.run(['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root),
                                '--base', self.base, '--head', self.base, '--config',
                                str(self.root/'sup/ci/test-scope.json')], capture_output=True, text=True)
        self.assertNotEqual(moved.returncode, 0)
        self.assertIn('checked-out HEAD', moved.stderr)
        self.assertIn('test_direct.py', json.loads(subprocess.run(
            ['python3', '-I', '-B', str(SELECTOR), '--root', str(self.root), '--base', self.base,
             '--head', head, '--config', str(self.root/'sup/ci/test-scope.json')],
            capture_output=True, text=True, check=True).stdout)['modules'])

    def test_MUTATION_INDIRECT_READER_DROPPED(self):
        self.write('sup/landing_parts/assembly.py', 'VALUE=2\n')
        self.commit('change assembly')
        modules = set(self.modules()['modules'])
        self.assertTrue({'test_landing_extraction.py', 'test_landing_extraction_revisions.py',
                         'test_behavior_reason_required.py'} <= modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/cmdlink/source.py', 'VALUE=2\n')
        self.commit('change cmdlink source')
        modules = set(self.modules()['modules'])
        self.assertTrue({'test_size_migration_landing.py', 'test_cmdlink_extraction.py',
                         'test_size_revision.py'} <= modules)

    def test_deleted_python_uses_base_content_to_select_importers(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.git('rm', 'sup/beta.py')
        self.commit('delete beta')
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= set(self.modules()['modules']))

    def test_MUTATION_UNMAPPED_SILENT(self):
        self.write('opaque.bin', 'opaque\n')
        self.commit('add opaque')
        result = self.modules()
        self.assertIn('opaque.bin', result['unmapped'])
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(result['modules']))
        self.assertNotIn('test_direct.py', result['modules'])

    def test_MUTATION_HIGH_RISK_NARROW(self):
        for path in ('sup/landing_parts/x.py', 'sup/checks/reader.py'):
            self.write(path, 'VALUE=2\n')
            self.commit('change '+path)
            result = self.modules()
            self.assertTrue({'test_reader.py', 'test_landing_extraction_revisions.py',
                             'test_behavior_reason_required.py'} <= set(result['modules']))
            self.assertIn(path, result['high_risk'])
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_CORE_OMITTED(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.commit('ordinary change')
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(self.modules()['modules']))


if __name__ == '__main__':
    unittest.main()
