"""Confirmed merge slot waits for the durable Task close entry point."""
# LIBRARY_ADMISSION: fixtures | Python@3.12 stdlib | pathlib/tempfile/subprocess | docs 2026-11-25 | test_p0_61.py
import os
import hashlib
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))
from task_close import cli, close, records, source_profiles


class MergeSlotTaskCloseTests(unittest.TestCase):
    def _fixture(self, repo=True, cli_status=0, provider_state='MERGED'):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        state = root / 'state'
        state.mkdir()
        work = root / 'work'
        work.mkdir()
        if repo:
            (work / 'repo').mkdir()
        installed = root / 'installed'
        cli = installed / 'sup' / 'task_close'
        cli.mkdir(parents=True)
        cli_path = cli / 'cli.py'
        cli_path.write_text(
            'from pathlib import Path\n'
            'import sys\n'
            'Path(sys.argv[sys.argv.index("--state") + 1], "cli-calls").write_text("called")\n'
            f'raise SystemExit({cli_status})\n',
            encoding='utf-8',
        )
        (state / 'current').write_text(f'7 {work}\n', encoding='utf-8')
        (state / 'fix').write_text('1\n', encoding='utf-8')
        (state / 'reviewed').write_text('head\n', encoding='utf-8')
        (state / 'merged').write_text('0\n', encoding='utf-8')
        source = root / 'source'
        (source / 'sup').mkdir(parents=True)
        (source / 'sup' / 'resource-lifetime.sh').write_text(
            'resource_lease() { return 0; }\n', encoding='utf-8')
        (source / 'sup' / 'merge-slot-yield.sh').write_text(
            'merge_slot_yield() { return 0; }\n', encoding='utf-8')
        binary = root / 'bin'
        binary.mkdir()
        gh = binary / 'gh'
        gh.write_text(
            '#!/bin/sh\ncase "$*" in *--jq*) echo false;; *) '
            'printf \'{"state":"%s"}\\n\' "$TEST_PROVIDER_STATE";; esac\n',
            encoding='utf-8',
        )
        gh.chmod(0o755)
        jq = binary / 'jq'
        jq.write_text('#!/bin/sh\ncat >/dev/null\necho "$TEST_PROVIDER_STATE"\n', encoding='utf-8')
        jq.chmod(0o755)
        self.state = state
        self.work = work
        self.cli = cli_path
        self.source = source
        self.binary = binary
        self.tg_fail = False
        self.provider_state = provider_state
        return root

    def _tick(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update({
            'BALOOT_SOURCE_ROOT': str(self.source),
            'TEST_STATE': str(self.state),
            'TEST_D': str(self.cli.parents[2]),
            'TG_FAIL': '1' if self.tg_fail else '0',
            'TEST_PROVIDER_STATE': self.provider_state,
            'PATH': str(self.binary) + os.pathsep + env['PATH'],
        })
        runner = (
            'S="$TEST_STATE"; D="$TEST_D"; R=fixture/repo; GOAL=1; merged=0\n'
            'log() { printf "%s\\n" "$*"; }\n'
            'tg() { '
            'printf "%s\\n" "tg" >> "$S/tg-calls"; '
            '[ -e "$S/ESCALATE-task-close-7" ] && printf "signal-before-alert\\n" >> "$S/order"; '
            '[ ! -e "$S/task-close-alert-refusal-7" ] && '
            '[ ! -e "$S/task-close-alert-missing-repo-7" ] && '
            'printf "alert-markers-after-send\\n" >> "$S/order"; '
            '[ -e "$S/task-close-alert-missing-repo-7" ] && printf "marker-present\\n" >> "$S/order"; '
            '[ -e "$S/task-close-alert-refusal-7" ] && printf "marker-present\\n" >> "$S/order"; '
            '[ "$TG_FAIL" = 0 ]; }\n'
            'source "$BALOOT_SOURCE_ROOT/sup/resource-lifetime.sh"\n'
            'source "$BALOOT_SOURCE_ROOT/sup/merge-slot-yield.sh"\n'
            f'source "{SUP / "baloot" / "active-slot.sh"}"\n'
        )
        return subprocess.run(
            ['bash', '-c', runner], cwd=ROOT, env=env,
            capture_output=True, text=True, timeout=10,
        )

    def test_missing_work_repo_alerts_once_and_retries(self):
        self._fixture(repo=False)
        for _ in range(2):
            result = self._tick()
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.state / 'current').exists())
        self.assertEqual((self.state / 'merged').read_text(), '0\n')
        self.assertTrue((self.state / 'ESCALATE-task-close-7').exists())
        self.assertTrue((self.state / 'task-close-missing-repo-7').exists())
        self.assertFalse((self.state / 'cli-calls').exists())
        self.assertEqual((self.state / 'tg-calls').read_text().splitlines(), ['tg'])
        self.assertEqual(
            (self.state / 'order').read_text().splitlines(),
            ['signal-before-alert', 'alert-markers-after-send'],
        )
        (self.work / 'repo').mkdir()
        result = self._tick()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'merged').read_text().strip(), '1')
        self.assertFalse((self.state / 'current').exists())
        self.assertFalse((self.state / 'task-close-missing-repo-7').exists())
        self.assertFalse((self.state / 'task-close-alert-missing-repo-7').exists())

    def test_persistent_cli_refusal_alerts_once_without_loop(self):
        self._fixture(cli_status=1)
        self.tg_fail = True
        for _ in range(2):
            result = self._tick()
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.state / 'current').exists())
        self.assertEqual((self.state / 'merged').read_text(), '0\n')
        self.assertTrue((self.state / 'ESCALATE-task-close-7').exists())
        self.assertTrue((self.state / 'task-close-refusal-7').exists())
        self.assertTrue((self.state / 'task-close-alert-refusal-7').exists())
        self.assertEqual((self.state / 'cli-calls').read_text(), 'called')
        self.assertEqual((self.state / 'tg-calls').read_text().splitlines(), ['tg'])
        self.assertEqual(
            (self.state / 'order').read_text().splitlines(),
            ['signal-before-alert', 'alert-markers-after-send'],
        )

    def test_notify_disabled_keeps_escalation_and_calls_real_tg_once(self):
        self._fixture(repo=False)
        source = (ROOT / 'baloot.sh').read_text(encoding='utf-8')
        start = source.index('tg() {')
        end = source.index('\n}\n. "$BALOOT_SOURCE_ROOT/sup/baloot/repair.sh"', start) + 2
        real_tg = source[start:end].replace('tg() {', 'tg_real() {', 1)
        env = dict(os.environ)
        env.update({
            'BALOOT_NOTIFY': '0',
            'BALOOT_SOURCE_ROOT': str(self.source),
            'TEST_STATE': str(self.state),
            'TEST_D': str(self.cli.parents[2]),
            'TG_FAIL': '0',
            'TEST_PROVIDER_STATE': 'MERGED',
            'PATH': str(self.binary) + os.pathsep + env['PATH'],
        })
        runner = (
            'S="$TEST_STATE"; D="$TEST_D"; R=fixture/repo; GOAL=1; merged=0\n'
            'log() { :; }\n'
            + real_tg + '\n'
            + 'tg() { printf "call\\n" >> "$S/tg-calls"; tg_real "$@"; }\n'
            + f'source "{SUP / "baloot" / "active-slot.sh"}"\n'
        )
        for _ in range(2):
            result = subprocess.run(
                ['bash', '-c', runner], cwd=ROOT, env=env,
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.state / 'ESCALATE-task-close-7').is_file())
        self.assertTrue((self.state / 'task-close-alert-missing-repo-7').is_file())
        self.assertEqual((self.state / 'tg-calls').read_text().splitlines(), ['call'])

    def test_closed_pr_path_skips_merge_cli(self):
        self._fixture(provider_state='CLOSED')
        result = self._tick()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'current').exists())
        self.assertFalse((self.state / 'cli-calls').exists())
        self.assertEqual((self.state / 'merged').read_text(), '0\n')

    def test_success_clears_hold_and_accounts_once(self):
        self._fixture()
        (self.state / 'ESCALATE-task-close-7').write_text('prior incident\n')
        (self.state / 'task-close-alert-refusal-7').touch()
        result = self._tick()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'merged').read_text().strip(), '1')
        self.assertFalse((self.state / 'ESCALATE-task-close-7').exists())
        self.assertFalse((self.state / 'task-close-alert-refusal-7').exists())
        self.assertEqual((self.state / 'cli-calls').read_text(), 'called')

    def test_closed_observation_is_never_accepted_by_merge_entry(self):
        with mock.patch.object(close.identity, 'observe', return_value={'terminal': 'closed'}):
            with self.assertRaisesRegex(ValueError, '^exact merged terminal observation required$'):
                close.reconcile_for_merge(Path('/unused'), '/unused', 7)

    def test_uncertain_merge_retains_task_custody(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            self._real_lease(state)
            before = (state / 'task-leases' / 'A6-21.json').read_bytes()
            with mock.patch.object(close.identity, 'observe', side_effect=OSError('network')):
                with self.assertRaisesRegex(
                        ValueError,
                        '^terminal remote observation uncertain; custody retained$'):
                    close.reconcile_for_merge(state, '/unused', 7)
            self.assertEqual((state / 'task-leases' / 'A6-21.json').read_bytes(), before)

    def test_non_task_merge_has_no_binding_and_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            observation = {
                'terminal': 'merged',
                'pr': {'number': 7, 'head': {'ref': 'feature'}},
            }
            with mock.patch.object(close.identity, 'observe', return_value=observation):
                self.assertIsNone(close.reconcile_for_merge(state, '/unused', 7))

    def test_cli_uses_installed_package_and_explicit_arguments(self):
        with mock.patch.object(cli, 'sys') as mocked_sys, \
                mock.patch.object(close, 'reconcile_for_merge', return_value=None) as reconcile:
            mocked_sys.path = list(sys.path)
            with mock.patch.object(cli.subprocess, 'run'):
                self.assertEqual(cli.main(['--state', '/state', '--repo', '/repo', '--pr', '7']), 0)
        reconcile.assert_called_once()
        args = reconcile.call_args.args
        self.assertEqual(args[:3], ('/state', '/repo', 7))
        with mock.patch.object(cli.subprocess, 'run') as run:
            reconcile.call_args.kwargs['wake']('event')
        self.assertTrue(run.call_args.kwargs['check'])

    def test_cli_wake_failure_returns_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory)
            systemctl = binary / 'systemctl'
            systemctl.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
            systemctl.chmod(0o755)
            environment = mock.patch.dict(os.environ, {'PATH': str(binary)})
            environment.start()
            self.addCleanup(environment.stop)

            def invoke_wake(*args, wake):
                wake('event')

            stderr = io.StringIO()
            with mock.patch.object(
                    close, 'reconcile_for_merge', side_effect=invoke_wake), \
                    contextlib.redirect_stderr(stderr):
                result = cli.main(['--state', '/state', '--repo', '/repo', '--pr', '7'])
            self.assertEqual(result, 1)

    def _real_lease(self, state, pr=7, branch='pilot/task', code='A6-21', creator_pid=123):
        generation = 'a' * 32
        packet = '# TASK\nTASK_CODE: A6-21\n'
        body = {'schema': 'task-source-profile/v2', 'files': {}, 'modes': {}, 'types': {}}
        profile_hash = hashlib.sha256(json.dumps(
            body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        ref = source_profiles.retain(state, dict(body, digest=profile_hash))
        row = {
            'task_code': code,
            'generation': generation,
            'packet': packet,
            'identity': {'pid': creator_pid, 'boot': 'boot', 'created': 4},
            'host': 'worker',
            'phase': 'bound',
            'branch': branch,
            'pr': pr,
            'source_profile_ref': ref,
        }
        records.save(state / 'task-leases' / (code + '.json'), row)
        (state / 'task-leases' / (code + '.md')).write_text(packet)
        tasks = state.parent / 'tasks'
        (tasks / 'locks').mkdir(parents=True, exist_ok=True)
        environment = mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(tasks)})
        environment.start()
        self.addCleanup(environment.stop)
        return row, tasks

    def _observed(self, pr=7, branch='pilot/task'):
        provider = {
            'number': pr,
            'state': 'closed',
            'merged': True,
            'head': {'sha': 'b' * 40, 'ref': branch, 'repo': {'full_name': records.REPO}},
            'base': {'ref': 'main', 'repo': {'full_name': records.REPO}},
        }
        observed = {
            'pr': provider,
            'main': 'c' * 40,
            'terminal': 'merged',
            'merge_sha': 'd' * 40,
            'provider_sha256': 'e' * 64,
        }
        identity = {
            'repo': records.REPO,
            'task_code': 'A6-21',
            'generation': 'a' * 32,
            'packet_sha256': hashlib.sha256(b'# TASK\nTASK_CODE: A6-21\n').hexdigest(),
            'pr': pr,
            'branch': branch,
            'head': 'b' * 40,
            'base_repo': records.REPO,
            'base_ref': 'main',
            'terminal': 'merged',
            'merge_sha': 'd' * 40,
        }
        admission = {'kind': 'retained-task-creation-v1', 'pr': pr}
        return observed, identity, admission

    def test_real_lease_closes_through_merge_reconciler_and_replays(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            row, tasks = self._real_lease(state)
            observed, identity, admission = self._observed()
            wake_calls = []
            env = mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(tasks)})
            env.start()
            self.addCleanup(env.stop)
            with mock.patch.object(close.identity, 'observe', return_value=observed), \
                    mock.patch.object(close.identity, 'binding', return_value=admission), \
                    mock.patch.object(close.identity, 'identify', return_value=identity):
                first = close.reconcile_for_merge(state, '/unused', 7, wake_calls.append)
                second = close.reconcile_for_merge(state, '/unused', 7, wake_calls.append)
            self.assertEqual(first, second)
            self.assertEqual(wake_calls, [first['event_id']])
            self.assertEqual(records.task(state, row['task_code'])['phase'], 'terminal')
            self.assertFalse((state / 'task-leases' / 'A6-21.md').exists())

    def test_null_pr_lease_matches_observed_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            self._real_lease(state, pr=None)
            observed, identity, admission = self._observed()
            with mock.patch.object(close.identity, 'observe', return_value=observed), \
                    mock.patch.object(close.identity, 'binding', return_value=admission), \
                    mock.patch.object(close.identity, 'identify', return_value=identity):
                result = close.reconcile_for_merge(state, '/unused', 7, lambda _: None)
            self.assertEqual(result['identity']['branch'], 'pilot/task')
            self.assertEqual(records.task(state, 'A6-21')['phase'], 'terminal')

    def test_multiple_bindings_refuse_before_reconciliation(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            row, _ = self._real_lease(state)
            second = dict(row, task_code='OTHER', generation='b' * 32)
            records.save(state / 'task-leases' / 'OTHER.json', second)
            observed, _, _ = self._observed()
            before = (state / 'task-leases' / 'A6-21.json').read_bytes()
            with mock.patch.object(close.identity, 'observe', return_value=observed):
                with self.assertRaisesRegex(
                        ValueError, '^exact retained terminal Task binding required$'):
                    close.reconcile_for_merge(state, '/unused', 7, lambda _: None)
            self.assertEqual(records.task(state, 'A6-21')['phase'], 'bound')
            self.assertEqual((state / 'task-leases' / 'A6-21.json').read_bytes(), before)

    def test_close_replays_after_each_durable_step(self):
        steps = ('task', 'projection', 'locks', 'completion', 'wake')
        for target in steps:
            with self.subTest(step=target), tempfile.TemporaryDirectory() as directory:
                state = Path(directory) / 'state'
                state.mkdir()
                self._real_lease(state)
                tasks = state.parent / 'tasks'
                observed, identity, admission = self._observed()
                env = mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(tasks)})
                env.start()
                original_save = records.save
                failed = []

                def crash_after_step(path, value):
                    original_save(path, value)
                    if (Path(path).parent.name == 'journals' and
                            target in value.get('steps', []) and not failed):
                        failed.append(target)
                        raise RuntimeError('simulated creator exit after ' + target)

                with mock.patch.object(close.identity, 'observe', return_value=observed), \
                        mock.patch.object(close.identity, 'binding', return_value=admission), \
                        mock.patch.object(close.identity, 'identify', return_value=identity), \
                        mock.patch.object(records, 'save', side_effect=crash_after_step):
                    with self.assertRaisesRegex(RuntimeError, 'simulated creator exit'):
                        close.reconcile_for_merge(state, '/unused', 7, lambda _: None)
                env.stop()
                self.assertEqual(failed, [target])
                with mock.patch.object(close.identity, 'observe', return_value=observed), \
                        mock.patch.object(close.identity, 'binding', return_value=admission), \
                        mock.patch.object(close.identity, 'identify', return_value=identity):
                    result = close.reconcile_for_merge(state, '/unused', 7, lambda _: None)
                journal = records.load(records.journal_path(state, result['event_id']))
                self.assertEqual(journal['steps'], ['task', 'projection', 'locks', 'completion', 'wake'])

    def test_wake_failure_leaves_journal_for_successful_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            _, tasks = self._real_lease(state)
            observed, identity, admission = self._observed()
            calls = []

            def wake(event_id):
                calls.append(event_id)
                if len(calls) == 1:
                    raise RuntimeError('wake unavailable')

            with mock.patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(tasks)}), \
                    mock.patch.object(close.identity, 'observe', return_value=observed), \
                    mock.patch.object(close.identity, 'binding', return_value=admission), \
                    mock.patch.object(close.identity, 'identify', return_value=identity):
                with self.assertRaisesRegex(RuntimeError, 'wake unavailable'):
                    close.reconcile_for_merge(state, '/unused', 7, wake)
                event_id = close._event_id(identity)
                journal = records.load(records.journal_path(state, event_id))
                self.assertNotIn('wake', journal['steps'])
                close.reconcile_for_merge(state, '/unused', 7, wake)
            self.assertEqual(calls, [event_id, event_id])
            journal = records.load(records.journal_path(state, event_id))
            self.assertEqual(journal['steps'][-1], 'wake')

    def test_creator_loss_before_binding_after_binding_and_after_merge(self):
        for phase in ('before-binding', 'after-binding', 'after-merge'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as directory:
                state = Path(directory) / 'state'
                state.mkdir()
                lease_pr = None if phase == 'before-binding' else 7
                creator = subprocess.Popen(
                    [sys.executable, '-c', 'import time; time.sleep(60)'],
                )
                self._real_lease(state, pr=lease_pr, creator_pid=creator.pid)
                creator.terminate()
                creator.wait(timeout=5)
                observed, identity, admission = self._observed()
                with mock.patch.object(close.identity, 'observe', return_value=observed), \
                        mock.patch.object(close.identity, 'binding', return_value=admission), \
                        mock.patch.object(close.identity, 'identify', return_value=identity):
                    result = close.reconcile_for_merge(state, '/unused', 7, lambda _: None)
                self.assertEqual(result['identity']['pr'], 7)
                self.assertEqual(records.task(state, 'A6-21')['phase'], 'terminal')

    def test_real_cli_runs_with_private_provider_and_git_stubs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / 'state'
            state.mkdir()
            repo = root / 'repo'
            repo.mkdir()
            binary = root / 'bin'
            binary.mkdir()
            provider = {
                'number': 7,
                'state': 'closed',
                'merged': True,
                'merged_at': '2026-11-25T00:00:00Z',
                'merge_commit_sha': 'd' * 40,
                'head': {
                    'sha': 'b' * 40,
                    'ref': 'ordinary-branch',
                    'repo': {'full_name': records.REPO},
                },
                'base': {'ref': 'main', 'repo': {'full_name': records.REPO}},
            }
            gh = binary / 'gh'
            gh.write_text(
                '#!/bin/sh\nprintf \'%s\\n\' "$TEST_PROVIDER"\n',
                encoding='utf-8',
            )
            gh.chmod(0o755)
            git = binary / 'git'
            git.write_text(
                '#!/bin/sh\ncase "$3" in rev-parse) echo "' + 'c' * 40 + '";; '
                'ls-remote) echo "' + 'c' * 40 + ' refs/heads/main";; esac\n',
                encoding='utf-8',
            )
            git.chmod(0o755)
            env = dict(os.environ)
            env.pop('PYTHONPATH', None)
            env['PATH'] = str(binary) + os.pathsep + env['PATH']
            env['TEST_PROVIDER'] = json.dumps(provider)
            result = subprocess.run(
                [sys.executable, '-B', str(SUP / 'task_close' / 'cli.py'),
                 '--state', str(state), '--repo', str(repo), '--pr', '7'],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
