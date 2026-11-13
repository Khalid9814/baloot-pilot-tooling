"""Policy regressions use temporary packages and injected installers only."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import lane_execute as execute
from lane_workflow import Job, Lane, Workflow, Step, LaneError


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for directory in [self.root, self.root/'apps/api']:
            directory.mkdir(parents=True, exist_ok=True)
            (directory/'package-lock.json').write_text('{}')
            (directory/'package.json').write_text(json.dumps({'scripts': {
                'test': 'vitest run', 'unit': 'vitest run --no-file-parallelism',
                'bad': 'echo vitest run', 'build': 'node build.js'}}))
            (directory/'node_modules').mkdir()

    def plan(self, command, cwd=None, receipt=True):
        import hashlib, inspect
        job = Job('fixture', 'fixture', 1, {}, None, [Step('policy fixture', run=command, working_directory=cwd)])
        lane = Lane('fixture', Workflow(Path('fixture.yml'), {}, {}, {}), job, [], {})
        installed = dict(exit_code=0, log_path='fixture.log', packages=[dict(
            package_dir=str(d), lockfile_sha256=hashlib.sha256((d/'package-lock.json').read_bytes()).hexdigest(),
            node_modules_present=(d/'node_modules').is_dir()) for d in [self.root, self.root/'apps/api']])
        if 'install_receipt' not in inspect.signature(execute._workflow_steps).parameters:
            return execute._workflow_steps(lane, self.root)
        return execute._workflow_steps(lane, self.root, installed if receipt else None)

    def test_n2_owner_install_is_refused(self):
        from lane_install_policy import install
        with self.assertRaisesRegex(LaneError, 'owner checkout'):
            install(Path('/home/khalid/work/baloot-platform'), self.root/'install.log')

    def test_n2_install_once_records_actual_packages(self):
        from lane_install_policy import install
        with patch('lane_admission.require_admission'), patch('wt.install_worktree') as installer, patch('wt.node_toolchain',return_value=('v24.fixture','11.fixture')):
            receipt = install(self.root, self.root/'install.log')
        installer.assert_called_once_with(self.root)
        self.assertEqual(receipt['exit_code'], 0)
        self.assertEqual(len(receipt['packages']), 2)
        self.assertTrue(all(p['node_modules_present'] for p in receipt['packages']))

    def test_p1_exact_installs_are_adapters(self):
        for command in ['npm ci', 'npm ci --prefer-offline', 'npm install', 'npm i',
                        'npm --prefix apps/api ci', 'npm ci --prefix apps/api']:
            with self.subTest(command=command):
                row = self.plan(command)[0]
                self.assertIn('local_adapter', row)
                self.assertIn('lockfile_sha256', row['install_evidence'])

    def test_p1_all_fail_closed_forms(self):
        (self.root/'other').mkdir()
        for command in ['npm --prefix other ci', 'npm ci; echo ok', 'npm ci || echo ok',
                        'npm ci | cat', 'npm ci &', 'npm ci > file', '(npm ci)',
                        'npm ci $(echo x)', 'pnpm install', 'yarn install', 'npx install',
                        'npm install example', 'npm ci --prefix=other', 'echo ok && npm ci; echo bad']:
            with self.subTest(command=command), self.assertRaisesRegex(LaneError, 'policy fixture'):
                self.plan(command)

    def test_r7_option_prefixed_and_implicit_installs_rejected(self):
        for command in ['npx --yes install', 'pnpm --dir . install',
                        'yarn --cwd . install', 'yarn', 'yarn --offline',
                        'pnpm', 'pnpm --dir .', 'npm --yes install',
                        'npx -y install', 'npx --package=foo install',
                        'npm clean-install', 'npm ic', 'npm in', 'npm --global in',
                        'npm --global', '/usr/bin/yarn install',
                        'env yarn install', 'echo ok && yarn --cwd . install',
                        'yarn --cwd . install; echo ok', 'yarn --cwd . install || true']:
            with self.subTest(command=command), self.assertRaisesRegex(LaneError, 'policy fixture'):
                self.plan(command)

    def test_r7_plan_only_rejects_option_prefixed_installs(self):
        import lane_install_policy as policy
        for command in ['npx --yes install', 'pnpm --dir . install',
                        'yarn --cwd . install', 'yarn', 'npm ci; echo ok', 'npm ci || true']:
            job = Job('fixture', 'fixture', 1, {}, None, [Step('policy fixture', run=command)])
            lane = Lane('fixture', Workflow(Path('fixture.yml'), {}, {}, {}), job, [], {})
            with self.subTest(command=command), patch.object(policy, 'selected_lanes', return_value=[lane]):
                self.assertEqual(policy.main([str(self.root), '--plan-only']), 2)

    def test_r7_residual_plan_validation_is_independent_of_adapter(self):
        import lane_install_policy as policy
        for command in ['yarn --cwd . install', 'npx --yes install', 'npx vitest run']:
            row = dict(name='policy fixture', run=command, cwd=str(self.root))
            with self.subTest(command=command), patch.object(policy, 'selected_lanes', return_value=[object()]), patch.object(execute, '_workflow_steps', return_value=[row]):
                self.assertEqual(policy.main([str(self.root), '--plan-only']), 2)

    def test_p1_missing_receipt_or_modules_rejected(self):
        with self.assertRaisesRegex(LaneError, 'policy fixture'):
            self.plan('npm ci', receipt=False)
        (self.root/'node_modules').rmdir()
        with self.assertRaisesRegex(LaneError, 'policy fixture'):
            self.plan('npm ci')

    def test_p1_chain_decomposes_in_order_with_prefix_cwd(self):
        rows = self.plan('npm ci --prefix ../.. && npm ci && npm --prefix ../.. run build && npx vitest run', 'apps/api')
        self.assertEqual(len(rows), 4)
        self.assertEqual([Path(r['install_evidence']['package_dir']) for r in rows[:2]], [self.root, self.root/'apps/api'])
        self.assertIn('--maxWorkers=2', rows[-1]['run'])
        self.assertEqual([r['chain_index'] for r in rows], [0, 1, 2, 3])
        self.assertEqual(len({r['chain_id'] for r in rows}), 1)

    def test_p2_direct_and_continuation_rewrites(self):
        for command in ['npx vitest run a.spec.ts', 'node node_modules/vitest/vitest.mjs run',
                        'npx vitest run \\\n a.spec.ts', 'X="$VALUE" npx vitest run']:
            with self.subTest(command=command):
                row = self.plan(command)[0]
                self.assertIn('--maxWorkers=2', row['run'])
                self.assertEqual(row['command_rewrites'][0]['before'], command)

    def test_p2_existing_limits_preserved(self):
        for flag in ['--maxWorkers=1', '--maxWorkers 3', '--no-file-parallelism']:
            command = 'npx vitest run '+flag
            row = self.plan(command)[0]
            self.assertEqual(row['run'], command)
            self.assertTrue(row['vitest_policy'])
            self.assertNotIn('command_rewrites', row)

    def test_p2_npm_script_is_proven(self):
        row = self.plan('npm test', 'apps/api')[0]
        self.assertEqual(row['run'], 'npm test -- --maxWorkers=2')
        row = self.plan('npm run unit', 'apps/api')[0]
        self.assertEqual(row['run'], 'npm run unit')
        self.assertIn('no-file-parallelism', str(row['vitest_policy']))

    def test_p2_unproven_script_and_unparsable_rejected(self):
        for command in ['npm run bad', 'npx vitest run "unterminated', 'npx vitest run || echo ok',
                        'echo ok; npx vitest run', 'npx vitest run # comment', 'npx vitest run --maxWorkers', 'npm run absent']:
            with self.subTest(command=command), self.assertRaisesRegex(LaneError, 'policy fixture'):
                self.plan(command)

    def test_p3_plan_only_and_negative_fixtures(self):
        import lane_install_policy as policy
        from unittest.mock import Mock
        for command, expected in [('npm ci && npx vitest run', 0), ('npm ci; echo ok', 2), ('npm ci || echo ok', 2)]:
            job = Job('fixture', 'fixture', 1, {}, None, [Step('policy fixture', run=command)])
            lane = Lane('fixture', Workflow(Path('fixture.yml'), {}, {}, {}), job, [], {})
            with patch.object(policy, 'selected_lanes', return_value=[lane]), patch('wt.install_worktree', side_effect=AssertionError('plan must not install')):
                self.assertEqual(policy.main([str(self.root), '--plan-only']), expected)

    # Shape introduced by PR #1717: a fixture wrapper delegates to a literal
    # single-quoted `/bin/bash -c` script containing a heredoc and Vitest.
    NESTED = ("set -Eeuo pipefail\n"
              "X=1 bash scripts/fixture.sh --output-dir \"$root\" -- /bin/bash -c '\n"
              "  set -Eeuo pipefail\n"
              "  cd /tmp/workspace/apps/api\n"
              "  cat > \"$OUT/c.mts\" <<\"CONFIG\"\n"
              "export default { ...(await import(\"x\")).default };\n"
              "CONFIG\n"
              "  A=\"$B\" env -u DATABASE_URL C=1 node node_modules/vitest/vitest.mjs run {flags} a.spec.ts\n"
              "  node verify.mjs --report \"$OUT/r.json\"\n"
              "' -- \"$SHA\"")

    def test_nested_shell_script_with_existing_cap_is_kept_byte_identical(self):
        command = self.NESTED.replace('{flags}', '--maxWorkers=2')
        row = self.plan(command)[0]
        self.assertEqual(row['run'], command)
        self.assertNotIn('command_rewrites', row)
        self.assertIn('existing --maxWorkers', str(row['vitest_policy']))

    def test_nested_shell_script_without_cap_is_capped_inside_the_quotes(self):
        command = self.NESTED.replace('{flags}', '--reporter=default')
        row = self.plan(command)[0]
        self.assertEqual(row['run'], command.replace('--reporter=default a.spec.ts',
                                                     '--reporter=default a.spec.ts --maxWorkers=2'))
        self.assertIn('appended --maxWorkers=2', str(row['vitest_policy']))
        import lane_install_policy as policy
        policy.validate_plan([row])  # the capped row passes the independent audit
        with self.assertRaisesRegex(LaneError, 'residual uncapped Vitest'):
            policy.validate_plan([{**row, 'run': command}])

    def test_nested_shell_script_fail_closed_forms(self):
        for command in ["bash -c 'npm ci'", "bash -c 'cd x; npm ci --prefix y'",
                        "sh -c 'npx vitest run' ; echo bad", "bash -c 'npx vitest run' $(echo x)",
                        "bash -c 'npx vitest run' # comment", 'bash -c "npx vitest run"',
                        "bash -c 'npm test'", "bash -c 'npm run unit'",
                        "npx vitest run -- bash -c 'echo x'",
                        "bash -c 'env -i npx vitest run'", "bash -c 'npx vitest run --maxWorkers'",
                        "bash -c 'npx vitest run' -- 'npx vitest run'"]:
            with self.subTest(command=command), self.assertRaisesRegex(LaneError, 'policy fixture'):
                self.plan(command)

    def test_nested_install_is_classified_as_install(self):
        import lane_install_policy as policy
        self.assertTrue(policy.has_install("/bin/bash -c 'cd a && npm ci'", 'policy fixture'))
        self.assertTrue(policy.has_install("bash x.sh -- sh -c 'yarn install'", 'policy fixture'))
        self.assertFalse(policy.has_install("bash -c 'npm run build'", 'policy fixture'))

    def test_env_launcher_prefix_is_capped(self):
        row = self.plan('env -u DATABASE_URL X=1 npx vitest run')[0]
        self.assertEqual(row['run'], 'env -u DATABASE_URL X=1 npx vitest run --maxWorkers=2')


if __name__ == '__main__':
    unittest.main()
