import json
import fnmatch
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[2]
SELECTOR = REPO/'sup/ci/select_tests.py'
SPEC = importlib.util.spec_from_file_location('scope_selector', SELECTOR)
SCOPE_SELECTOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCOPE_SELECTOR)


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
            'high_risk': ['sup/checks/**', 'sup/prep/**', 'sup/landing_parts/**',
                          'sup/cmdlink/**', 'runtime-entry-inventory*',
                          '**/runtime-entry-inventory*'],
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
        self.write('sup/tests/helper_x.py', 'VALUE=1\n')
        self.write('sup/tests/test_bare_sibling.py', 'import helper_x\n')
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

    def test_shipped_config_matches_issue_lists_and_every_risk_pattern(self):
        config = json.loads((REPO / 'sup/ci/test-scope.json').read_text())
        self.assertEqual(config['import_depth'], 1)
        self.assertEqual(config['core'], [
            'test_merge_slot_required_checks.py', 'test_main_known.py',
            'test_health_invariants.py', 'test_checks_judge_attempts.py',
            'test_size_migration_landing.py', 'test_baloot_enforcement_wiring.py',
            'test_isolation_setup.py', 'test_pilot_git_metadata_bounds.py', 'e2e/smoke.py',
        ])
        self.assertEqual(config['high_risk'], [
            'AGENTS.md', 'CLAUDE.md', '.codex/**', '.github/**',
            'sup/checks/**', 'sup/prep/**', 'sup/landing_parts/**', 'sup/cmdlink/**',
            'sup/enforce-0b-manifest.json', 'sup/enforce-0c-manifest.json',
            'sup/enforce-case-map.json', '*extraction*.json',
            '*behavior-revisions*.json', '*runtime-entry-inventory*',
            'sup/ci/select_tests.py', 'sup/ci/test-scope.json',
        ])
        paths = {
            'AGENTS.md',
            '.github/workflows/pilot-qualification.yml',
            'sup/checks/size_guard.py',
            'sup/prep/snapshot.py',
            'sup/landing_parts/__init__.py',
            'sup/cmdlink/source.py',
            'sup/landing_parts/extraction.json',
            'sup/tests/runtime-entry-inventory.json',
            'sup/enforce-0b-manifest.json',
            'sup/enforce-0c-manifest.json',
            'sup/enforce-case-map.json',
            'sup/ci/select_tests.py',
            'sup/ci/test-scope.json',
        }
        shipped = {path.relative_to(REPO).as_posix() for path in REPO.rglob('*') if path.is_file()}
        self.assertTrue(paths <= shipped)
        for path in paths:
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern)
                    for pattern in config['high_risk']),
                path,
            )
        no_current_path = {'CLAUDE.md', '.codex/**'}
        for pattern in set(config['high_risk']) - no_current_path:
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern) for path in shipped),
                pattern,
            )
        for path in ('root-extraction.json', 'sup/nested/extraction.json',
                     'root-behavior-revisions.json', 'sup/nested/behavior-revisions.json',
                     'runtime-entry-inventory.json',
                     'sup/tests/runtime-entry-inventory.json'):
            self.assertTrue(
                any(fnmatch.fnmatchcase(path, pattern)
                    for pattern in config['high_risk']),
                path,
            )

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

    def test_dotted_imports_select_changed_ancestor_package_initializer(self):
        for filename, statement in (
            ('test_dotted_import.py', 'import sup.repair_lifecycle.worker\n'),
            ('test_from_package_import.py', 'from sup.repair_lifecycle import worker\n'),
        ):
            with self.subTest(statement=statement):
                self.write('sup/repair_lifecycle/__init__.py', 'VERSION=1\n')
                self.write('sup/repair_lifecycle/worker.py', 'VALUE=1\n')
                self.write('sup/tests/'+filename, statement)
                self.commit('package import fixture')
                self.base = self.git('rev-parse', 'HEAD')
                self.write('sup/repair_lifecycle/__init__.py', 'VERSION=2\n')
                self.commit('change package initializer')
                self.assertIn(filename, self.modules()['modules'])
                self.base = self.git('rev-parse', 'HEAD')

    def test_indirect_reader_seed_uses_shortest_distance_at_depth_one(self):
        config = json.loads((self.root/'sup/ci/test-scope.json').read_text())
        config['import_depth'] = 1
        (self.root/'sup/ci/test-scope.json').write_text(json.dumps(config))
        self.write('sup/landing_parts/assembly.py', 'VALUE=1\n')
        self.write('sup/checks/assembly_reader.py',
                   "import sup.landing_parts.assembly\n"
                   "SOURCE='sup/landing_parts/assembly.py'\n")
        self.write('sup/tests/test_assembly_reader.py',
                   'from sup.checks import assembly_reader\n')
        self.commit('depth-one reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/landing_parts/assembly.py', 'VALUE=2\n')
        self.commit('change assembly')
        self.assertIn('test_assembly_reader.py', self.modules()['modules'])

    def test_reverse_closure_is_seed_order_independent_at_depth_one(self):
        target, reader, importer = 'assembly.py', 'reader.py', 'test_reader.py'
        reverse = {target: {reader}, reader: {importer}}
        no_string_edges = lambda _item: set()
        seeds = [reader, target]
        expected = {target, reader, importer}
        self.assertEqual(SCOPE_SELECTOR.reverse_closure(
            seeds, reverse, no_string_edges, 1), expected)
        self.assertEqual(SCOPE_SELECTOR.reverse_closure(
            list(reversed(seeds)), reverse, no_string_edges, 1), expected)

    def test_real_landing_assembly_depth_one_selects_extraction_test(self):
        head = self.git('-C', str(REPO), 'rev-parse', 'HEAD')
        base = self.git('-C', str(REPO), 'merge-base', 'HEAD', 'origin/main')
        with patch.object(SCOPE_SELECTOR, 'changed_paths',
                          return_value=['sup/landing_parts/assembly.py']):
            result = SCOPE_SELECTOR.run(REPO, base, head, REPO/'sup/ci/test-scope.json')
        self.assertIn('test_landing_extraction.py', result['modules'])

    def test_MUTATION_SYSPATH_ROOT_DROPPED(self):
        self.write('sup/landing_parts/x.py', 'VALUE=2\n')
        self.commit('change landing part')
        self.assertIn('test_syspath.py', self.modules()['modules'])

    def test_MUTATION_SYSPATH_TESTS_ROOT_DROPPED(self):
        self.write('sup/tests/helper_x.py', 'VALUE=2\n')
        self.commit('change bare sibling helper')
        self.assertIn('test_bare_sibling.py', self.modules()['modules'])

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

    def test_high_risk_reader_expansion_covers_landing_and_cmdlink(self):
        self.write('sup/checks/indirect_only.py',
                   "SOURCE='reader-prefix:sup/landing_parts/other-part.py'\n")
        self.write('sup/tests/test_indirect_only.py', 'from sup.checks import indirect_only\n')
        self.commit('indirect reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/landing_parts/assembly.py', 'VALUE=2\n')
        self.commit('assembly change read only by indirect verifier')
        modules = set(self.modules()['modules'])
        self.assertIn('test_indirect_only.py', modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/landing_parts/assembly.py', 'VALUE=3\n')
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

    def test_MUTATION_INDIRECT_READER_DROPPED(self):
        self.write('sup/data/reader-manifest.json', '{"version": 1}\n')
        self.write('sup/checks/manifest_reader.py',
                   "MANIFEST='reader-path:sup/data/reader-manifest.json:active'\n")
        self.write('sup/tests/test_manifest_reader.py',
                   'from sup.checks import manifest_reader\n')
        config = json.loads((self.root/'sup/ci/test-scope.json').read_text())
        config['import_depth'] = 1
        (self.root/'sup/ci/test-scope.json').write_text(json.dumps(config))
        self.commit('manifest reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/data/reader-manifest.json', '{"version": 2}\n')
        self.commit('change manifest consumed by reader')
        self.assertIn('test_manifest_reader.py', self.modules()['modules'])

    def test_deleted_python_uses_base_content_to_select_importers(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.git('rm', 'sup/beta.py')
        self.commit('delete beta')
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= set(self.modules()['modules']))

    def test_deleted_import_target_alone_selects_direct_and_transitive_importers(self):
        self.git('rm', 'sup/beta.py')
        self.commit('delete beta only')
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= set(self.modules()['modules']))

    def test_test_basename_outside_discovery_root_is_unmapped(self):
        path = 'companion/devtools/tests/test_gate_imports_ast.py'
        self.write(path, 'VALUE=1\n')
        self.commit('add out-of-scope test basename')
        result = self.modules()
        self.assertIn(path, result['unmapped'])
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(result['modules']))

    def test_MUTATION_UNMAPPED_SILENT(self):
        self.write('opaque.bin', 'opaque\n')
        self.commit('add opaque')
        result = self.modules()
        self.assertIn('opaque.bin', result['unmapped'])
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(result['modules']))
        self.assertNotIn('test_direct.py', result['modules'])

    def test_unreferenced_supported_paths_are_reported_unmapped(self):
        for path, body in (
            ('unmapped/script.sh', '#!/bin/sh\n'),
            ('unmapped/data.json', '{"unused": true}\n'),
            ('unmapped/notes.md', '# unused\n'),
        ):
            self.write(path, body)
            self.commit('add '+path)
            result = self.modules()
            self.assertIn(path, result['unmapped'], result)
            self.base = self.git('rev-parse', 'HEAD')

    def test_MUTATION_HIGH_RISK_NARROW(self):
        paths = ('sup/landing_parts/target.py', 'sup/checks/target.py',
                 'sup/prep/target.py', 'sup/cmdlink/target.py')
        self.write('sup/checks/high_risk_reader.py',
                   "SOURCE='reader-prefix:sup/landing_parts/;sup/checks/;"
                   "sup/prep/;sup/cmdlink/'\n")
        self.write('sup/tests/test_high_risk_reader.py',
                   'from sup.checks import high_risk_reader\n')
        for path in paths:
            self.write(path, 'VALUE=1\n')
        self.commit('high-risk reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        for path in paths:
            self.write(path, 'VALUE=2\n')
            self.commit('change '+path)
            result = self.modules()
            self.assertIn('test_high_risk_reader.py', result['modules'])
            self.assertIn(path, result['high_risk'])
            self.base = self.git('rev-parse', 'HEAD')

    def test_high_risk_expansion_alone_selects_reader_test(self):
        self.write('sup/checks/expansion_only.py',
                   "SOURCE='reader-prefix:sup/checks/other-reader.py'\n")
        self.write('sup/tests/test_expansion_only.py', 'from sup.checks import expansion_only\n')
        self.commit('expansion-only reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/checks/target.py', 'VALUE=2\n')
        self.commit('change read only by high-risk expansion')
        result = self.modules()
        self.assertIn('test_expansion_only.py', result['modules'])
        self.assertIn('sup/checks/target.py', result['high_risk'])

    def test_real_runtime_inventory_path_is_labeled_high_risk(self):
        path = 'sup/tests/runtime-entry-inventory.json'
        self.write(path, '{"version": 1}\n')
        self.commit('runtime inventory baseline')
        self.base = self.git('rev-parse', 'HEAD')
        self.write(path, '{"version": 2}\n')
        self.commit('change runtime inventory')
        self.assertIn(path, self.modules()['high_risk'])

    def test_MUTATION_CORE_OMITTED(self):
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.commit('ordinary change')
        self.assertTrue({'test_core.py', 'e2e/smoke.py'} <= set(self.modules()['modules']))


if __name__ == '__main__':
    unittest.main()
