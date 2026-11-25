"""Confirmed merge slot waits for the durable Task close entry point."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))
from task_close import cli, close


class MergeSlotTaskCloseTests(unittest.TestCase):
    def _fixture(self, repo=True, cli_status=0):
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
            '#!/bin/sh\ncase "$*" in *--jq*) echo false;; *) echo \'{"state":"MERGED"}\';; esac\n',
            encoding='utf-8',
        )
        gh.chmod(0o755)
        jq = binary / 'jq'
        jq.write_text('#!/bin/sh\ncat >/dev/null\necho MERGED\n', encoding='utf-8')
        jq.chmod(0o755)
        self.state = state
        self.work = work
        self.cli = cli_path
        self.source = source
        self.binary = binary
        self.tg_fail = False
        return root

    def _tick(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.update({
            'BALOOT_SOURCE_ROOT': str(self.source),
            'TEST_STATE': str(self.state),
            'TEST_D': str(self.cli.parents[2]),
            'TG_FAIL': '1' if self.tg_fail else '0',
            'PATH': str(self.binary) + os.pathsep + env['PATH'],
        })
        runner = (
            'S="$TEST_STATE"; D="$TEST_D"; R=fixture/repo; GOAL=1; merged=0\n'
            'log() { printf "%s\\n" "$*"; }\n'
            'tg() { [ "$TG_FAIL" = 0 ]; }\n'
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
        (self.work / 'repo').mkdir()
        result = self._tick()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'merged').read_text().strip(), '1')
        self.assertFalse((self.state / 'current').exists())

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
        self.assertTrue((self.state / 'task-close-alert-7').exists())
        self.assertEqual((self.state / 'cli-calls').read_text(), 'called')

    def test_success_clears_hold_and_accounts_once(self):
        self._fixture()
        (self.state / 'ESCALATE-task-close-7').write_text('prior incident\n')
        (self.state / 'task-close-alert-7').touch()
        result = self._tick()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'merged').read_text().strip(), '1')
        self.assertFalse((self.state / 'ESCALATE-task-close-7').exists())
        self.assertFalse((self.state / 'task-close-alert-7').exists())

    def test_closed_observation_is_never_accepted_by_merge_entry(self):
        with mock.patch.object(close.identity, 'observe', return_value={'terminal': 'closed'}):
            with self.assertRaisesRegex(ValueError, '^exact merged terminal observation required$'):
                close.reconcile_for_merge(Path('/unused'), '/unused', 7)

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


if __name__ == '__main__':
    unittest.main()
