"""Signals certify isolation only with a traced recipient or a failed call."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from sup.tests import test_isolation as fixtures
from isolation_audit import access_events, seal, sha, verify


LIVE = Path('/home/khalid/work/baloot-autopilot3/baloot-state/isolation/'
            '20261112T040548Z-8910301fd850')


class SignalTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.EvidenceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root
        (self.root / 'trace.124').write_text('3.900 +++ killed by SIGKILL +++\n')

    def check_signal(self, call, allowed):
        self.fixture.add_trace_line('3.200 ' + call)
        events, complete = access_events(self.root, self.fixture.config, 'prove')
        self.assertEqual(complete, allowed)
        event = next(e for e in events if e['time'] == '3.200')
        self.assertEqual(event['would_deny'], not allowed)
        self.assertIn('target', event)
        self.assertNotIn('phase', event)
        (self.root / 'access.json').write_text(json.dumps(events))
        # Claimed completeness cannot bypass raw signal-target validation.
        seal(self.root, self.fixture.config, 'test-run', 'prove', 0, True)
        if allowed:
            verify(self.root)
        else:
            with self.assertRaisesRegex(ValueError, 'syscall log is incomplete'):
                verify(self.root)
        return event

    def test_internal_annotated_kill_passes(self):
        event = self.check_signal("kill(2 /* 124 in strace's PID NS */, SIGKILL) = 0", True)
        self.assertTrue(event['signalled'])
        self.assertEqual(event['target'], "2 /* 124 in strace's PID NS */")
        self.assertEqual(event['target_pids'], ['124'])

    def test_esrch_group_kill_passes(self):
        event = self.check_signal('kill(-167, SIGKILL) = -1 ESRCH (No such process)', True)
        self.assertFalse(event['signalled'])
        self.assertEqual(event['target'], '-167')

    def test_kill_to_untraced_host_pid_fails(self):
        self.check_signal("kill(2 /* 999 in strace's PID NS */, SIGKILL) = 0", False)

    def test_kill_with_no_annotation_fails_even_if_number_is_traced(self):
        self.check_signal('kill(124, SIGKILL) = 0', False)

    def test_unknown_pidfd_send_signal_fails(self):
        self.check_signal('pidfd_send_signal(5, SIGKILL, NULL, 0) = 0', False)

    def test_pidfd_annotation_does_not_prove_descriptor_origin(self):
        self.check_signal("pidfd_send_signal(5 /* 124 in strace's PID NS */, SIGKILL, NULL, 0) = 0", False)

    def test_failed_unknown_pidfd_signalled_nothing(self):
        self.check_signal('pidfd_send_signal(5, SIGKILL, NULL, 0) = -1 EBADF (Bad file descriptor)', True)

    def test_successful_group_cannot_be_proved_by_leader_annotation(self):
        self.check_signal("kill(-2 /* 124 in strace's PID NS */, SIGKILL) = 0", False)

    def test_zero_target_is_not_a_single_traced_pid(self):
        self.check_signal("kill(0 /* 124 in strace's PID NS */, SIGKILL) = 0", False)

    def test_broadcast_target_is_not_a_single_traced_pid(self):
        self.check_signal("kill(-1 /* 124 in strace's PID NS */, SIGKILL) = 0", False)

    def test_missing_result_fails(self):
        self.check_signal("kill(2 /* 124 in strace's PID NS */, SIGKILL) = ?", False)

    def test_internal_annotated_tkill_passes(self):
        self.check_signal("tkill(2 /* 124 in strace's PID NS */, SIGKILL) = 0", True)

    def test_unannotated_tkill_fails(self):
        self.check_signal('tkill(124, SIGKILL) = 0', False)

    def test_internal_annotated_tgkill_passes(self):
        event = self.check_signal("tgkill(1 /* 123 in strace's PID NS */, "
                                  "2 /* 124 in strace's PID NS */, SIGKILL) = 0", True)
        self.assertEqual(event['target_pids'], ['123', '124'])

    def test_tgkill_untraced_recipient_fails(self):
        self.check_signal("tgkill(1 /* 123 in strace's PID NS */, "
                          "2 /* 999 in strace's PID NS */, SIGKILL) = 0", False)

    def test_tgkill_unproven_process_fails(self):
        self.check_signal("tgkill(123, 2 /* 124 in strace's PID NS */, SIGKILL) = 0", False)

    def test_annotation_elsewhere_cannot_prove_target(self):
        self.check_signal("kill(2, SIGKILL /* 124 in strace's PID NS */) = 0", False)


class LiveSignalEvidenceTests(unittest.TestCase):
    @unittest.skipUnless(LIVE.is_dir(), 'live evidence is available only on the investigation host')
    def test_live_copy_rederived_and_resealed_verifies(self):
        before = {p.name: sha(p) for p in LIVE.iterdir() if p.is_file()}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'evidence'
            shutil.copytree(LIVE, root)
            config = json.loads((root / 'config.json').read_text())
            receipt = json.loads((root / 'receipt.json').read_text())
            with self.assertRaisesRegex(ValueError, 'launcher did not certify'):
                verify(root)
            events, complete = access_events(root, config, receipt['mode'])
            self.assertTrue(complete)
            signals = [e for e in events if 'signalled' in e]
            self.assertEqual(len(signals), 5)
            self.assertEqual(sum(e['signalled'] for e in signals), 1)
            self.assertTrue(all(not e['would_deny'] for e in signals))
            successful = next(e for e in signals if e['signalled'])
            self.assertEqual(successful['target_pids'], ['924924'])
            self.assertIn('+++ killed by SIGKILL +++', (root / 'trace.924924').read_text())
            # Sealing alone must still reject the stale derived access log.
            seal(root, config, receipt['run_id'], receipt['mode'], 0, complete)
            with self.assertRaisesRegex(ValueError, 'derived access log differs'):
                verify(root)
            (root / 'access.json').write_text(json.dumps(events))
            with self.assertRaisesRegex(ValueError, 'modified'):
                verify(root)
            seal(root, config, receipt['run_id'], receipt['mode'], 0, complete)
            verify(root)
        self.assertEqual(before, {p.name: sha(p) for p in LIVE.iterdir() if p.is_file()})


if __name__ == '__main__':
    unittest.main()
