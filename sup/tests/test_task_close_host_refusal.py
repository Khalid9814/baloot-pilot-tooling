"""Task close refuses non-central hosts before observation or state changes."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
ROOT = SUP.parent
sys.path.insert(0, str(SUP))
from task_close import close

SKNANA = 'Task close requires khalidWorks; sknana worker refused'
UNSUPPORTED = 'Task close requires khalidWorks; unsupported worker host refused'
OBSERVATION = 'terminal remote observation uncertain; custody retained'
ENTRIES = (close.reconcile, close.reconcile_for_merge)


class TaskCloseHostRefusalTests(unittest.TestCase):
    def _state(self, root):
        state = root / 'state'
        state.mkdir(mode=0o700)
        return state

    def _assert_empty_private_state(self, state):
        self.assertEqual(list(state.rglob('*')), [])
        self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)

    def test_reconcile_refuses_sknana_before_observation(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry.__name__), tempfile.TemporaryDirectory() as directory:
                state = self._state(Path(directory))
                with mock.patch.dict(os.environ, {'BALOOT_HOST': 'sknana'}), \
                        mock.patch.object(close.identity, 'observe', side_effect=AssertionError) as observe:
                    with self.assertRaises(ValueError) as caught:
                        entry(state, '/unused', 7)
                self.assertEqual(str(caught.exception), SKNANA)
                observe.assert_not_called()
                self._assert_empty_private_state(state)

    def test_reconcile_for_merge_refuses_sknana_before_observation(self):
        self.test_reconcile_refuses_sknana_before_observation()

    def test_host_refusal_precedes_pr_validation(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry.__name__), mock.patch.dict(
                    os.environ, {'BALOOT_HOST': 'sknana'}):
                with self.assertRaises(ValueError) as caught:
                    entry('/unused', '/unused', 0)
                self.assertEqual(str(caught.exception), SKNANA)

    def test_unknown_host_refused_before_observation(self):
        values = ('SKNANA', 'sknana ', 'khalidworks', 'khalidWorks ', 'Suknana', 'aqar')
        for host in values:
            for entry in ENTRIES:
                with self.subTest(host=host, entry=entry.__name__), \
                        tempfile.TemporaryDirectory() as directory:
                    state = self._state(Path(directory))
                    with mock.patch.dict(os.environ, {'BALOOT_HOST': host}), \
                            mock.patch.object(close.identity, 'observe', side_effect=AssertionError) as observe:
                        with self.assertRaises(ValueError) as caught:
                            entry(state, '/unused', 7)
                    self.assertEqual(str(caught.exception), UNSUPPORTED)
                    observe.assert_not_called()
                    self._assert_empty_private_state(state)

    def test_central_hosts_reach_observation(self):
        for host in (None, '', 'khalidWorks'):
            for entry in ENTRIES:
                with self.subTest(host=host, entry=entry.__name__), \
                        tempfile.TemporaryDirectory() as directory:
                    state = self._state(Path(directory))
                    env = {} if host is None else {'BALOOT_HOST': host}
                    with mock.patch.dict(os.environ, env, clear=False), \
                            mock.patch.object(close.identity, 'observe', side_effect=RuntimeError('stub')) as observe:
                        with self.assertRaises(ValueError) as caught:
                            entry(state, '/unused', 7)
                    self.assertEqual(str(caught.exception), OBSERVATION)
                    self.assertEqual(observe.call_count, 1)
                    self.assertEqual(stat.S_IMODE(state.stat().st_mode), 0o700)


class TaskCloseHostRefusalCliTests(unittest.TestCase):
    def _run_cli(self, root, host):
        state = root / 'state'
        state.mkdir()
        binary = root / 'bin'
        binary.mkdir()
        marker = root / 'marker'
        for name in ('gh', 'git', 'systemctl'):
            stub = binary / name
            stub.write_text(
                '#!/bin/sh\nprintf "%s\\n" "' + name + '" >> "$TASK_CLOSE_MARKER"\nexit 1\n',
                encoding='utf-8',
            )
            stub.chmod(0o755)
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        env.pop('BALOOT_HOST', None)
        if host is not None:
            env['BALOOT_HOST'] = host
        env['PATH'] = str(binary) + os.pathsep + env['PATH']
        env['TASK_CLOSE_MARKER'] = str(marker)
        result = subprocess.run(
            [sys.executable, '-B', str(SUP / 'task_close' / 'cli.py'),
             '--state', str(state), '--repo', '/unused', '--pr', '7'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
        )
        return result, state, marker

    def test_real_cli_refuses_worker_hosts_before_any_effect(self):
        for host, expected in (('sknana', SKNANA), ('aqar', UNSUPPORTED)):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as directory:
                result, state, marker = self._run_cli(Path(directory), host)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, expected + '\n')
                self.assertEqual(result.stdout, '')
                self.assertFalse(marker.exists())
                self.assertEqual(list(state.rglob('*')), [])

    def test_real_cli_central_hosts_reach_observation(self):
        for host in (None, '', 'khalidWorks'):
            with self.subTest(host=host), tempfile.TemporaryDirectory() as directory:
                result, state, marker = self._run_cli(Path(directory), host)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, OBSERVATION + '\n')
                self.assertEqual(marker.read_text(encoding='utf-8').splitlines()[0], 'gh')
                self.assertEqual(list(state.rglob('*')), [])


if __name__ == '__main__':
    unittest.main()
