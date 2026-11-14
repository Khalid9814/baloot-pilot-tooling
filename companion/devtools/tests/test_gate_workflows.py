"""Regression tests for workflow inputs in the machine gate's affected selector."""

import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import PackageManifest
from gate import add_test_specs, run_spec


class WorkflowSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.workflow = '.github/workflows/mobile-release-candidate-ci.yml'
        self.tests = {
            'scripts/ci/ci-4x-workflow.test.mjs',
            'scripts/ci/ci-cost-cache.test.mjs',
            'scripts/ci-parity-report-gates.npm-cache.workflow.test.mjs',
            'scripts/verify-draft-pr-workflows.test.mjs',
        }
        self.cli = 'scripts/verify-draft-pr-workflows.mjs'
        self.write(self.workflow, 'name: fixture\non: push\njobs: {}\n')
        self.write(self.cli, "export const directory = '.github/workflows';\n")
        for name in self.tests:
            self.write(name, "import test from 'node:test';\nconst directory = '.github/workflows';\n")
        self.write('package.json', '{}')
        self.write('apps/api/package.json', '{}')
        self.manifests = [
            PackageManifest(self.repo / 'package.json', {}),
            PackageManifest(self.repo / 'apps/api/package.json', {}),
        ]
        # Reuse the repository's declared compiler; never install a dependency.
        worktree = Path(os.environ.get('GATE_TEST_WORKTREE', Path(__file__).resolve().parents[3] / 'baloot-platform'))
        compiler = worktree / 'node_modules/typescript'
        self.assertTrue(compiler.is_dir(), f'repository TypeScript is required: {compiler}')
        (self.repo / 'node_modules').mkdir()
        (self.repo / 'node_modules/typescript').symlink_to(compiler, target_is_directory=True)

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def select(self, changed, covered=None):
        return add_test_specs(self.repo, self.manifests, changed, False, Path('/tools/heavy.sh'), covered)

    def node_paths(self, specs):
        return {name for spec in specs if spec.argv and spec.argv[:2] == ['node', '--test']
                for name in spec.argv[2:]}

    def assert_refusal(self, specs):
        self.assertTrue(any(spec.unavailable for spec in specs), specs)
        with contextlib.redirect_stdout(io.StringIO()):
            results = [run_spec(spec, self.repo) for spec in specs if spec.unavailable]
        self.assertEqual([result.exit_code for result in results], [127])

    def test_workflow_only_selects_workflow_tests_and_cli(self):
        specs = self.select([self.workflow])
        self.assertEqual(self.node_paths(specs), self.tests)
        self.assertIn(['node', self.cli], [spec.argv for spec in specs])
        self.assertFalse(any(spec.unavailable for spec in specs))
        self.assertFalse(any('Vitest' in spec.label for spec in specs))

    def test_docs_and_unknown_diffs_still_refuse_with_exit_127(self):
        for changed in [[], ['docs/example.md'], ['unknown/input.xyz'],
                        ['docs/mobile-release-candidate-ci.yml'],
                        ['.github/workflows-extra/fixture.yml'],
                        ['.github/workflows/nested/fixture.yml'],
                        ['.github/workflows/fixture.txt'], ['.github/workflows/fixture.yml.bak'],
                        ['.github/workflows/fixture.YML'], ['/.github/workflows/fixture.yml']]:
            with self.subTest(changed=changed):
                specs = self.select(changed)
                self.assert_refusal(specs)
                self.assertIn('no affected test inputs were selected', specs[0].unavailable)

    def test_mixed_diff_selects_union_of_workflow_node_and_vitest_inputs(self):
        self.write('scripts/helper.mjs', 'export const value = 1;\n')
        self.write('scripts/helper.test.mjs', "import test from 'node:test';\nimport './helper.mjs';\n")
        self.write('apps/api/src/example.ts', 'export const value = 1;\n')
        changed = [self.workflow, 'scripts/helper.mjs', 'apps/api/src/example.ts']
        specs = self.select(changed)
        self.assertEqual(self.node_paths(specs), self.tests | {'scripts/helper.test.mjs'})
        self.assertIn(['node', self.cli], [spec.argv for spec in specs])
        vitest = [spec for spec in specs if 'Vitest' in spec.label]
        self.assertEqual(len(vitest), 2)
        api = next(spec for spec in vitest if spec.cwd == self.repo / 'apps/api')
        self.assertEqual(api.argv[2:4], ['related', 'src/example.ts'])
        self.assertFalse(any(spec.unavailable for spec in specs))

    def test_new_yaml_workflow_and_deleted_workflow_still_select_audits(self):
        for workflow in ['.github/workflows/future.yaml', self.workflow]:
            with self.subTest(workflow=workflow):
                if (self.repo / workflow).exists():
                    (self.repo / workflow).unlink()
                self.assertEqual(self.node_paths(self.select([workflow])), self.tests)

    def test_workflow_coverage_does_not_hide_selected_workflow_checks(self):
        covered = {self.repo / name for name in self.tests}
        specs = self.select([self.workflow], covered)
        self.assertEqual(self.node_paths(specs), self.tests)
        self.assertIn(['node', self.cli], [spec.argv for spec in specs])

    def test_imported_coverage_inventory_drives_selection_and_is_not_cached(self):
        test = 'scripts/parity.test.mjs'
        self.write(test, "import test from 'node:test';\nimport './contract.mjs';\n")
        self.write('scripts/contract.mjs', f'export const workflows = [{self.workflow!r}];\n')
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests | {test})
        self.write('scripts/contract.mjs', "export const workflows = ['.github/workflows/other.yml'];\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests)

    def test_indirect_node_runner_is_discovered_and_vitest_is_not_selected(self):
        self.write('scripts/runtime.mjs', "export { default as test } from 'node:test';\n")
        self.write('scripts/wrapped.test.mjs',
                   f"import {{ test }} from './runtime.mjs';\nconst workflows = [{self.workflow!r}];\n")
        self.write('scripts/vitest.test.mjs', f"import {{ test }} from 'vitest';\nconst workflows = [{self.workflow!r}];\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests | {'scripts/wrapped.test.mjs'})

    def test_comments_and_other_workflow_contracts_are_not_coverage(self):
        self.write('scripts/comment.test.mjs', f"import test from 'node:test';\n// {self.workflow!r}\n")
        self.write('scripts/other.test.mjs', "import test from 'node:test';\nconst w = '.github/workflows/other.yml';\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests)

    def test_path_join_and_template_directory_contracts_are_discovered(self):
        for expression in ["path.join(root, '.github', 'workflows', 'mobile-release-candidate-ci.yml')",
                           "`.github/workflows/${name}`"]:
            with self.subTest(expression=expression):
                test = 'scripts/joined.test.mjs'
                self.write(test, f"import test from 'node:test';\nconst workflow = {expression};\n")
                self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests | {test})

    def test_dynamic_path_middle_does_not_manufacture_workflow_coverage(self):
        self.write('scripts/unknown-path.test.mjs',
                   "import test from 'node:test';\nconst workflow = path.join(root, '.github', unknown, 'workflows');\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests)

    def test_imports_outside_repository_including_symlinks_are_not_coverage(self):
        for name in self.tests:
            (self.repo / name).unlink()
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory) / 'contract.mjs'
            outside.write_text(f'export const workflow = {self.workflow!r};\n')
            for symlink in [False, True]:
                with self.subTest(symlink=symlink):
                    if symlink:
                        (self.repo / 'scripts/link.mjs').symlink_to(outside)
                        reference = './link.mjs'
                    else:
                        reference = os.path.relpath(outside, self.repo / 'scripts')
                    self.write('scripts/escape.test.mjs', f"import test from 'node:test';\nimport {reference!r};\n")
                    self.assert_refusal(self.select([self.workflow]))

    def test_literal_path_normalization_uses_filesystem_contract(self):
        test = 'scripts/normalized.test.mjs'
        self.write(test, "import test from 'node:test';\nconst workflow = '.github/workflows/./mobile-release-candidate-ci.yml';\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests | {test})

    def test_unrelated_unbuilt_package_import_does_not_poison_selection(self):
        self.write('scripts/package.test.mjs', "import test from 'node:test';\nimport '../dist/missing.js';\n")
        self.assertEqual(self.node_paths(self.select([self.workflow])), self.tests)

    def test_missing_cli_or_compiler_fails_closed(self):
        (self.repo / self.cli).unlink()
        self.assert_refusal(self.select([self.workflow]))
        self.write(self.cli, '')
        (self.repo / 'node_modules/typescript').unlink()
        self.assert_refusal(self.select([self.workflow]))

    def test_uncovered_workflow_fails_closed_even_when_cli_exists(self):
        for name in self.tests:
            (self.repo / name).unlink()
        specs = self.select([self.workflow])
        self.assert_refusal(specs)
        self.assertIn('no proven workflow test coverage', specs[0].unavailable)

    def test_malformed_contract_fails_closed(self):
        self.write('scripts/broken.test.mjs', "import test from 'node:test';\nconst x = ;\n")
        specs = self.select([self.workflow])
        self.assert_refusal(specs)
        self.assertIn('cannot parse workflow contract', specs[0].unavailable)

    def test_localci_workflow_inventory_selects_its_tests_without_heavy_lanes(self):
        localci = self.repo / 'localci'
        self.write('localci/lane_workflow.py', "LANE_SPECS = (('mobile-release-candidate-ci.yml', 'job', 'lane'),)\n")
        self.write('localci/test_lanes.py', '')
        with patch('gate_workflow_inputs.LOCALCI_DIR', localci):
            specs = self.select([self.workflow])
            checks = [spec for spec in specs if spec.label == 'affected localci workflow tests']
            self.assertEqual(len(checks), 1)
            self.assertEqual(checks[0].argv[1:], ['-m', 'unittest', 'discover', '-s', str(localci), '-p', 'test_lanes.py'])
            self.assertEqual(checks[0].env['LOCALCI_TEST_WORKTREE'], str(self.repo))
            self.assertFalse(any(Path(arg).name in {'heavy.sh', 'lanes.py'} for spec in specs for arg in spec.argv))
            self.write('localci/lane_workflow.py', "LANE_SPECS = (('other.yml', 'job', 'lane'),)\n")
            self.assertFalse(any(spec.label == 'affected localci workflow tests' for spec in self.select([self.workflow])))

    def test_localci_missing_malformed_or_executable_inventory_fails_closed(self):
        localci = self.repo / 'localci'
        marker = self.repo / 'executed'
        self.write('localci/test_lanes.py', '')
        for source in [None, 'LANE_SPECS = ()', 'OTHER = ()', 'LANE_SPECS = (("../x.yml", "job", "lane"),)',
                       'LANE_SPECS = (("x.yml", "job"),)', 'LANE_SPECS = (("x.yml", 1, "lane"),)',
                       'LANE_SPECS = syntax error', f'LANE_SPECS = open({str(marker)!r}, "w")']:
            with self.subTest(source=source), patch('gate_workflow_inputs.LOCALCI_DIR', localci):
                if source is not None:
                    self.write('localci/lane_workflow.py', source)
                self.assert_refusal(self.select([self.workflow]))
                self.assertFalse(marker.exists(), 'inventory must never be executed')

    def test_selected_cli_retains_real_failure_exit_code(self):
        self.write(self.cli, 'process.exit(23);\n')
        specs = self.select([self.workflow])
        cli_spec = next(spec for spec in specs if spec.argv == ['node', self.cli])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_spec(cli_spec, self.repo).exit_code, 23)


class CompositeSelectionTests(unittest.TestCase):
    def setUp(self):
        from test_gate_composites import ACTION, WORKFLOW, fixture_repository
        self.action, self.workflow = ACTION, WORKFLOW
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.write = fixture_repository(self.repo)
        for args in [('init', '-q'), ('add', '.'),
                     ('-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'base'),
                     ('update-ref', 'refs/remotes/origin/main', 'HEAD')]:
            subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True)
        self.manifests = [PackageManifest(self.repo / 'package.json', {}),
                          PackageManifest(self.repo / 'apps/api/package.json', {})]

    def select(self, changed):
        return add_test_specs(self.repo, self.manifests, changed, False, Path('/unused/heavy.sh'))

    def node_paths(self, specs):
        return {name for spec in specs if spec.argv and spec.argv[:2] == ['node', '--test']
                for name in spec.argv[2:]}

    def test_action_only_selects_caller_tests_and_draft_cli(self):
        specs = self.select([self.action])
        self.assertIn('scripts/workflow.test.mjs', self.node_paths(specs))
        self.assertIn(['node', 'scripts/verify-draft-pr-workflows.mjs'], [s.argv for s in specs])
        self.assertFalse(any(s.unavailable for s in specs), specs)

    def test_action_literal_contract_covers_its_caller_workflow(self):
        (self.repo / 'scripts/workflow.test.mjs').unlink()
        self.write('scripts/action-contract.test.mjs',
                   f"import test from 'node:test';\nconst action = {self.action!r};\n")
        for changed in [[self.action], [self.workflow]]:
            with self.subTest(changed=changed):
                self.assertIn('scripts/action-contract.test.mjs', self.node_paths(self.select(changed)))

    def test_base_snapshot_retains_a_rewired_action_caller(self):
        self.write('.github/actions/other/action.yml', (self.repo / self.action).read_text())
        self.write(self.workflow, (self.repo / self.workflow).read_text().replace('actions/preflight', 'actions/other'))
        subprocess.run(['git', 'add', '.'], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-qm', 'rewire caller'], cwd=self.repo, check=True, capture_output=True)
        self.assertIn('scripts/workflow.test.mjs', self.node_paths(self.select([self.action])))

    def test_head_snapshot_retains_an_uncommitted_rewired_action_caller(self):
        other = '.github/actions/other/action.yml'
        self.write(other, (self.repo / self.action).read_text())
        self.write(self.workflow, (self.repo / self.workflow).read_text().replace('actions/preflight', 'actions/other'))
        subprocess.run(['git', 'add', '.'], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(['git', '-c', 'user.name=fixture', '-c', 'user.email=fixture@example.invalid',
                        'commit', '-qm', 'new caller'], cwd=self.repo, check=True, capture_output=True)
        self.write(self.workflow, (self.repo / self.workflow).read_text().replace('actions/other', 'actions/preflight'))
        self.assertIn('scripts/workflow.test.mjs', self.node_paths(self.select([other])))

    def test_nested_action_only_change_reaches_the_transitive_caller(self):
        nested = '.github/actions/nested/action.yaml'
        self.write(nested, (self.repo / self.action).read_text())
        self.write(self.action, 'runs:\n  using: composite\n  steps:\n'
                   '    - name: Nested\n      uses: ./.github/actions/nested\n')
        self.assertIn('scripts/workflow.test.mjs', self.node_paths(self.select([nested])))

    def test_changed_action_union_keeps_direct_workflow_coverage(self):
        other = '.github/workflows/other.yml'
        self.write(other, 'jobs: {}\n')
        self.write('scripts/other.test.mjs', f"import test from 'node:test';\nconst workflow = {other!r};\n")
        self.assertEqual(self.node_paths(self.select([self.action, other])),
                         {'scripts/workflow.test.mjs', 'scripts/other.test.mjs'})

    def test_deleted_missing_cyclic_escaping_and_unowned_actions_fail_closed(self):
        original = (self.repo / self.action).read_text()
        for content in [None, original.replace('composite', 'node24'),
                        'runs:\n  using: composite\n  steps:\n    - uses: ./.github/actions/preflight\n',
                        'runs:\n  using: composite\n  steps:\n    - uses: ./../escape\n']:
            with self.subTest(content=content):
                if content is None:
                    (self.repo / self.action).unlink()
                else:
                    self.write(self.action, content)
                specs = self.select([self.action])
                self.assertTrue(any(s.unavailable for s in specs), specs)
                self.assertIn('workflow', specs[0].label)
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(run_spec(specs[0], self.repo).exit_code, 127)
        self.write(self.action, original)
        self.write('.github/actions/unowned/action.yaml', original)
        self.assertTrue(any(s.unavailable for s in self.select(['.github/actions/unowned/action.yaml'])))

    def test_action_only_selects_related_localci_tests(self):
        localci = self.repo / 'localci'
        self.write('localci/lane_workflow.py', "LANE_SPECS = (('fixture.yml', 'job', 'lane'),)\n")
        self.write('localci/test_lanes.py', '')
        with patch('gate_workflow_inputs.LOCALCI_DIR', localci):
            specs = self.select([self.action])
        self.assertTrue(any(s.label == 'affected localci workflow tests' for s in specs))


if __name__ == '__main__':
    unittest.main()
