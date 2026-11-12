"""Only a documented, childless process-creation restart is complete evidence."""
from pathlib import Path
import tempfile
import unittest

from sup.tests import test_isolation as fixtures
from isolation_audit import access_events, process_coverage, trace_complete


EVIDENCE = ('1794468296.316382 clone(child_stack=NULL, '
            'flags=CLONE_CHILD_CLEARTID|CLONE_CHILD_SETTID|SIGCHLD, '
            'child_tidptr=0x7908ebc09a10) = ? ERESTARTNOINTR (To be restarted)')
RESTART = '? ERESTARTNOINTR (To be restarted)'
CALLS = {
    'clone': EVIDENCE.split(' ', 1)[1].split(' = ', 1)[0],
    'clone3': 'clone3({flags=0, exit_signal=SIGCHLD, stack=NULL}, 88)',
    'fork': 'fork()',
    'vfork': 'vfork()',
}


class ProcessRestartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = fixtures.fixture_config(self.root)
        self.parent = self.root / 'trace.3194026'
        self.child = self.root / 'trace.3194084'
        self.child.write_text('1794468296.900000 +++ exited with 0 +++\n')

    def write_calls(self, *lines):
        self.parent.write_text(
            '1794468296.000000 openat(AT_FDCWD, "/run/iso-agent-start", '
            'O_RDONLY) = 3</run/iso-agent-start>\n' +
            '\n'.join(lines) + '\n1794468296.974104 +++ exited with 0 +++\n')

    def assert_coverage(self, expected):
        paths = sorted(self.root.glob('trace.*'))
        self.assertEqual(process_coverage(paths), expected)
        events, complete = access_events(self.root, self.config, 'prove')
        self.assertEqual(complete, expected)
        self.assertEqual([e['syscall'] for e in events], ['openat'])

    def test_exact_evidence_restart_then_traced_clone(self):
        self.write_calls(EVIDENCE,
            "1794468296.453407 " + CALLS['clone'] +
            " = 64 /* 3194084 in strace's PID NS */")
        self.assertTrue(trace_complete(self.parent))
        self.assert_coverage(True)

    def test_restart_then_traced_child_for_each_creation_call(self):
        for call in CALLS.values():
            with self.subTest(call=call):
                self.write_calls('1794468296.316382 ' + call + ' = ' + RESTART,
                                 '1794468296.453407 ' + call + ' = 3194084')
                self.assertTrue(trace_complete(self.parent))
                self.assert_coverage(True)

    def test_restart_does_not_hide_untraced_restarted_child(self):
        self.child.unlink()
        for call in CALLS.values():
            with self.subTest(call=call):
                self.write_calls('1794468296.316382 ' + call + ' = ' + RESTART,
                                 '1794468296.453407 ' + call +
                                 " = 64 /* 3194084 in strace's PID NS */")
                self.assert_coverage(False)

    def test_other_unknown_results_remain_incomplete(self):
        for result in ('?', '? ERESTARTSYS (To be restarted if SA_RESTART is set)',
                       '? ERESTARTNOHAND (To be restarted if no handler)',
                       '? ERESTART_RESTARTBLOCK (Interrupted by signal)',
                       '? EINTR (Interrupted system call)', '? UNKNOWN (To be restarted)',
                       '???', '? <unavailable>'):
            for call in CALLS.values():
                with self.subTest(call=call, result=result):
                    self.write_calls('1794468296.316382 ' + call + ' = ' + result)
                    self.assert_coverage(False)

    def test_restart_rendering_must_be_exact(self):
        for result in ('? ERESTARTNOINTR', '? ERESTARTNOINTR (Interrupted)',
                       RESTART + ' extra', RESTART + ' ',
                       RESTART.replace('?', '??'),
                       '? ERESTARTNOINTR (To be restarted) = ?'):
            with self.subTest(result=result):
                self.write_calls(EVIDENCE.split(' = ', 1)[0] + ' = ' + result)
                self.assert_coverage(False)

    def test_missing_result_remains_incomplete(self):
        for call in CALLS.values():
            for suffix in ('', ' ='):
                with self.subTest(call=call, suffix=suffix):
                    self.write_calls('1794468296.316382 ' + call + suffix)
                    self.assert_coverage(False)

    def test_clone_untraced_remains_incomplete_even_with_restart(self):
        for call in (CALLS['clone'], CALLS['clone3']):
            for result in (RESTART, '3194084', '0', '-1 EAGAIN'):
                with self.subTest(call=call, result=result):
                    self.write_calls('1794468296.316382 ' +
                        call.replace('flags=', 'flags=CLONE_UNTRACED|') + ' = ' + result)
                    self.assert_coverage(False)

    def test_restart_does_not_hide_incomplete_child_trace(self):
        self.child.write_text('1794468296.900000 openat( <unfinished ...>\n')
        self.write_calls(EVIDENCE, '1794468296.453407 fork() = 3194084')
        self.assertTrue(process_coverage(sorted(self.root.glob('trace.*'))))
        self.assertFalse(access_events(self.root, self.config, 'prove')[1])

    def test_unfinished_process_calls_remain_incomplete(self):
        for name in CALLS:
            with self.subTest(name=name):
                self.write_calls(EVIDENCE,
                    '1794468296.453407 ' + name + '( <unfinished ...>')
                self.assertFalse(trace_complete(self.parent))
                self.assert_coverage(False)


if __name__ == '__main__':
    unittest.main()
