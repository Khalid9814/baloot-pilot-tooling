"""Regression tests for governor STOP outcomes and receipt-window scoping."""
import ast
import os
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from heavy_receipts import Ancestry, Journal, episodes

ROOT = Path(__file__).resolve().parents[2]
HEADER = '1970-01-01T00:00:00Z start HIGH=20.0 LOW=14.0 dry=False\n'
LEGACY_BAD = '1970-01-01T00:16:41Z STOP load=21.0 roots=[30, 99] pids=1 :: a; b\n'
RESUME = '1970-01-01T00:16:43Z RESUME 1 pids (load=13.0)\n'
NEW = ('1970-01-01T00:16:41Z STOP load=21.0 roots=[30, 99] '
       'stopped_roots=[30] exited_roots=[99] skipped_roots=[] pids=1 :: a; b\n')


def load_governor():
    # Omit the old unguarded entry point when testing the unchanged base.
    source = ast.parse((ROOT / 'loadgov.py').read_text())
    if (isinstance(source.body[-1], ast.Expr) and isinstance(source.body[-1].value, ast.Call)
            and isinstance(source.body[-1].value.func, ast.Name)
            and source.body[-1].value.func.id == 'main'):
        source.body.pop()
    module = types.ModuleType('isolated_loadgov')
    module.__file__ = str(ROOT / 'loadgov.py')
    exec(compile(source, module.__file__, 'exec'), module.__dict__)
    return module


class StopProducerTests(unittest.TestCase):
    def setUp(self):
        self.gov = load_governor()
        self.gov.DRY = False
        self.table = {30: (1, 10.0, 'node vitest'),
                      31: (30, 1.0, 'worker'), 99: (1, 9.0, 'node tsc')}
        self.gov.stopped = []

    def test_root_exits_between_selection_and_stop(self):
        signals = []
        def send(fd, sig):
            signals.append((fd, sig))
            if fd == 199 and sig == signal.SIGSTOP:
                raise ProcessLookupError()
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=lambda pid: pid + 100), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=send), \
             mock.patch.object(self.gov, 'procs', return_value=self.table), \
             mock.patch.object(self.gov, 'log') as log:
            self.gov.stop_selected([30, 99], self.table, 21.0)
            message = log.call_args.args[0]
            self.assertIn('roots=[30, 99] stopped_roots=[30] exited_roots=[99] skipped_roots=[] pids=2', message)
            self.assertIn((130, signal.SIGSTOP), signals)
            self.assertIn((131, signal.SIGSTOP), signals)
            self.gov.resume('max-stop-reached')
        self.assertIn((130, signal.SIGCONT), signals)
        self.assertIn((131, signal.SIGCONT), signals)
        self.assertNotIn((199, signal.SIGCONT), signals)

    def test_changed_or_vanished_identity_never_receives_sigstop(self):
        current = {30: (1, 1.0, 'unrelated process'), 31: (30, 1.0, 'worker')}
        signals = []
        def pin(pid):
            if pid == 99:
                raise ProcessLookupError()
            return pid + 100
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=pin), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=lambda fd, sig: signals.append((fd, sig))), \
             mock.patch.object(self.gov, 'procs', return_value=current), \
             mock.patch.object(self.gov, 'log') as log:
            self.gov.stop_selected([30, 99], self.table, 21.0)
            self.assertIn('stopped_roots=[] exited_roots=[99] skipped_roots=[30] pids=0', log.call_args.args[0])
        self.assertFalse(any(sig == signal.SIGSTOP for _, sig in signals))
        self.assertEqual(self.gov.stopped, [])

    def test_exited_root_does_not_stop_its_orphaned_child(self):
        signals = []
        def send(fd, sig):
            signals.append((fd, sig))
            if fd == 130 and sig == signal.SIGSTOP:
                raise ProcessLookupError()
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=lambda pid: pid + 100), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=send), \
             mock.patch.object(self.gov, 'procs', return_value=self.table), \
             mock.patch.object(self.gov, 'log'):
            self.gov.stop_selected([30], self.table, 21.0)
        self.assertNotIn((131, signal.SIGSTOP), signals)
        self.assertEqual(self.gov.stopped, [])

    def test_nested_selected_root_is_stopped_once_and_recorded(self):
        table = {**self.table, 32: (31, 2.0, 'node tsc')}
        signals = []
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=lambda pid: pid + 100), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=lambda fd, sig: signals.append((fd, sig))), \
             mock.patch.object(self.gov, 'procs', return_value=table), \
             mock.patch.object(self.gov, 'log') as log:
            self.gov.stop_selected([30, 32], table, 21.0)
            self.assertIn('roots=[30, 32] stopped_roots=[30, 32] exited_roots=[] skipped_roots=[] pids=3', log.call_args.args[0])
            self.gov.resume('max-stop-reached')
        self.assertEqual(signals.count((132, signal.SIGSTOP)), 1)
        self.assertEqual(signals.count((132, signal.SIGCONT)), 1)

    def test_nested_exited_root_does_not_stop_descendants_through_outer_tree(self):
        table = {30: (1, 10.0, 'node vitest'), 31: (30, 1.0, 'worker'),
                 99: (31, 9.0, 'node tsc'), 100: (99, 1.0, 'worker')}
        signals = []
        def send(fd, sig):
            signals.append((fd, sig))
            if fd == 199 and sig == signal.SIGSTOP:
                raise ProcessLookupError()
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=lambda pid: pid + 100), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=send), \
             mock.patch.object(self.gov, 'procs', return_value=table), \
             mock.patch.object(self.gov, 'log') as log:
            self.gov.stop_selected([30, 99], table, 21.0)
            self.assertIn('stopped_roots=[30] exited_roots=[99] skipped_roots=[] pids=2', log.call_args.args[0])
            self.gov.resume('max-stop-reached')
        self.assertNotIn((200, signal.SIGSTOP), signals)

    def test_unexpected_failure_resumes_already_stopped_pids(self):
        signals = []
        def send(fd, sig):
            signals.append((fd, sig))
            if fd == 131 and sig == signal.SIGSTOP:
                raise RuntimeError('injected failure')
        with mock.patch.object(self.gov.os, 'pidfd_open', side_effect=lambda pid: pid + 100), \
             mock.patch.object(self.gov.os, 'close'), \
             mock.patch.object(self.gov.signal, 'pidfd_send_signal', side_effect=send), \
             mock.patch.object(self.gov, 'procs', return_value=self.table), \
             mock.patch.object(self.gov, 'log'):
            with self.assertRaisesRegex(RuntimeError, 'injected failure'):
                self.gov.stop_selected([30], self.table, 21.0)
        self.assertIn((130, signal.SIGCONT), signals)
        self.assertEqual(self.gov.stopped, [])

    def test_actual_child_is_stopped_and_resumed_via_its_pidfd(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)', 'vitest-fixture'])
        try:
            table = self.gov.procs()
            self.assertIn(child.pid, table)
            with mock.patch.object(self.gov, 'log') as log:
                self.gov.stop_selected([child.pid], table, 21.0)
                self.assertIn(f'stopped_roots=[{child.pid}]', log.call_args.args[0])
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    state = Path(f'/proc/{child.pid}/stat').read_text().rpartition(')')[2].split()[0]
                    if state == 'T':
                        break
                    time.sleep(.01)
                self.assertEqual(state, 'T')
                self.gov.resume('max-stop-reached')
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    state = Path(f'/proc/{child.pid}/stat').read_text().rpartition(')')[2].split()[0]
                    if state != 'T':
                        break
                    time.sleep(.01)
                self.assertNotEqual(state, 'T')
        finally:
            if self.gov.stopped:
                with mock.patch.object(self.gov, 'log'):
                    self.gov.resume('sigterm')
            child.terminate()
            child.wait(timeout=5)

    def test_max_stop_still_starts_and_observes_grace(self):
        class EndLoop(Exception):
            pass
        def fake_stop(roots, table, load):
            self.gov.stopped.append((30, 130))
        def fake_resume(reason):
            self.gov.stopped.clear()
        with mock.patch.object(self.gov.signal, 'signal'), \
             mock.patch.object(self.gov, 'log'), \
             mock.patch.object(self.gov.os.path, 'exists', return_value=True), \
             mock.patch.object(self.gov, 'procs', return_value={30: self.table[30]}), \
             mock.patch.object(self.gov.subprocess, 'run'), \
             mock.patch.object(self.gov.time, 'time', side_effect=[1000, 1241, 1300, 1361]), \
             mock.patch.object(self.gov.time, 'sleep', side_effect=[None, None, None, EndLoop]), \
             mock.patch('builtins.open', mock.mock_open(read_data='21.0 0 0')), \
             mock.patch.object(self.gov, 'stop_selected', side_effect=fake_stop) as stop, \
             mock.patch.object(self.gov, 'resume', side_effect=fake_resume) as resume:
            with self.assertRaises(EndLoop):
                self.gov.main()
        self.assertEqual(stop.call_count, 2)
        resume.assert_called_once_with('max-stop-reached')


class StopReceiptTests(unittest.TestCase):
    def assess(self, content, start, end):
        tracker = Ancestry(10, boot_time=0, ticks_per_second=100)
        table = {1: (0, 1), 10: (1, 100), 30: (10, 300), 90: (1, 400)}
        tracker.observe(table, 999.5)
        tracker.observe(table, 1001.5)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'loadgov.log'
            path.write_text(HEADER)
            journal = Journal(path)
            with path.open('a') as stream:
                stream.write(content)
            return journal.finish(start, end, tracker)

    def test_legacy_inconsistency_only_invalidates_overlapping_window(self):
        data = LEGACY_BAD + RESUME
        for start, end in ((1000.5, 1004), (1003.5, 1003.6)):
            with self.subTest(start=start):
                outcome = self.assess(data, start, end)
                self.assertEqual(outcome['validity'], 'INVALID_UNKNOWN')
                self.assertTrue(any('inconsistent STOP record' in e for e in outcome['provenance_errors']))
        for start, end in ((999, 1000), (1004, 1005)):
            with self.subTest(start=start):
                self.assertEqual(self.assess(data, start, end)['validity'], 'VALID')
        with self.assertRaisesRegex(ValueError, 'inconsistent STOP record'):
            episodes((HEADER + data).encode())

    def test_unclosed_legacy_inconsistency_stays_unknown_after_stop(self):
        self.assertEqual(self.assess(LEGACY_BAD, 999, 1000)['validity'], 'VALID')
        self.assertEqual(self.assess(LEGACY_BAD, 1004, 1005)['validity'], 'INVALID_UNKNOWN')

    def test_new_format_uses_only_stopped_roots_for_attribution(self):
        outcome = self.assess(NEW + RESUME, 1000.5, 1004)
        self.assertEqual(outcome['validity'], 'INVALID_SUSPENDED')
        event = outcome['loadgov_intervals'][0]
        self.assertEqual(event['root_pids'], [30])
        self.assertEqual(event['selected_root_pids'], [30, 99])
        self.assertEqual(event['exited_roots'], [99])
        # The unobserved exited PID must not turn an unrelated actual STOP unknown.
        unrelated = NEW.replace('roots=[30, 99]', 'roots=[90, 99]', 1).replace('stopped_roots=[30]', 'stopped_roots=[90]')
        self.assertEqual(self.assess(unrelated + RESUME, 1000.5, 1004)['validity'], 'VALID')

    def test_all_exited_allows_next_stop_without_resume(self):
        empty = NEW.replace('stopped_roots=[30] exited_roots=[99]', 'stopped_roots=[] exited_roots=[30, 99]').replace('pids=1', 'pids=0')
        later = NEW  # Two records can legitimately share the logger's one-second timestamp.
        result = self.assess(empty + later + RESUME, 1000.5, 1004)
        self.assertEqual(result['validity'], 'INVALID_SUSPENDED')
        self.assertEqual(len(result['suspended_intervals']), 1)

    def test_malformed_lines_and_invalid_outcomes_fail_closed_even_outside_window(self):
        cases = [
            NEW.replace('exited_roots=[99]', 'exited_roots=[]'),
            NEW.replace('exited_roots=[99]', 'exited_roots=[30, 99]'),
            NEW.replace('exited_roots=[99]', 'exited_roots=[99, 99]'),
            NEW.replace('exited_roots=[99]', 'exited_roots=[true]'),
            NEW.replace('exited_roots=[99]', 'exited_roots=[-99]'),
            NEW.replace('exited_roots=[99]', 'exited_roots=[88]'),
            NEW.replace('skipped_roots=[]', 'skipped_roots=[99]'),
            NEW.replace(' pids=1', ' pids=0'),
            NEW.replace('stopped_roots=[30] exited_roots=[99]', 'stopped_roots=[30, 99] exited_roots=[]'),
            NEW.replace('stopped_roots=[30]', 'stopped_roots=[]'),
            NEW.replace(' skipped_roots=[]', ''),
            NEW.replace('exited_roots=[99]', 'exited_roots=[99] extra=1'),
            '1970-01-01T00:16:41Z MALFORMED\n',
        ]
        for line in cases:
            for start, end in ((1000.5, 1004), (1004, 1005)):
                with self.subTest(line=line, start=start):
                    self.assertEqual(self.assess(line + RESUME, start, end)['validity'], 'INVALID_UNKNOWN')


if __name__ == '__main__':
    unittest.main()
