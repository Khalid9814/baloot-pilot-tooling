"""Submitter teardown regressions: real signals, isolated sessions/locks, FIFO gates."""
import ctypes
import fcntl
import json
import os
import shlex
import signal
import subprocess
import sys
import unittest
from pathlib import Path

from heavy_slots import SlotRefused, process_identity
from tests import test_heavy_reentrant as reentrant


class HeavyAsyncDetachTests(unittest.TestCase):
    def setUp(self):
        fixture = reentrant.HeavyReentrantTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.root, self.script, self.env = fixture.root, fixture.script, fixture.env
        self.wait_for = fixture.wait_for
        self.evidence = {}
        # Reap orphaned fixture workers ourselves, including the known-bad Bash
        # wrapper. Otherwise kill -0 can mistake an unreaped zombie for a worker.
        libc = ctypes.CDLL(None, use_errno=True)
        prior = ctypes.c_int()
        self.assertEqual(libc.prctl(37, ctypes.byref(prior), 0, 0, 0), 0)
        self.assertEqual(libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(lambda: libc.prctl(36, prior.value, 0, 0, 0))
        self.addCleanup(self.stop_fixtures)

    def members(self, session=None):
        result = []
        for path in Path('/proc').glob('[0-9]*/stat'):
            pid = int(path.parent.name)
            try:
                identity = process_identity(pid)
                if session is not None:
                    if identity['session'] != session:
                        continue
                elif str(self.root).encode() not in (path.parent / 'cmdline').read_bytes():
                    continue
                identity['pgrp'] = os.getpgid(pid)
                result.append(identity)
            except (OSError, SlotRefused):
                continue
        return result

    def stop_fixtures(self):
        for record in self.members():
            self.assertNotEqual(record['pid'], os.getpid())
            try:
                os.kill(record['pid'], signal.SIGKILL)
            except ProcessLookupError:
                pass
        # All orphaned descendants belong to this serial test runner.
        while True:
            try:
                os.waitpid(-1, 0)
            except ChildProcessError:
                break

    def teardown_submission(self, mode, queued=False, capacity=2, stop=False):
        (self.root / '.heavy-slots').write_text(str(capacity) + '\n')
        locks = []
        if queued:
            for slot in range(1, capacity + 1):
                stream = (self.root / f'lock-{slot}.lock').open('a+')
                self.addCleanup(stream.close)
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locks.append(stream)
        fifo = self.root / 'release.fifo'
        os.mkfifo(fifo)
        release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(lambda: os.close(release))
        ready = self.root / 'child.ready'
        payload = ("from pathlib import Path\n"
                   f"with Path({str(fifo)!r}).open() as gate:\n"
                   f" Path({str(ready)!r}).touch()\n"
                   " gate.read(1)\n"
                   "print('survived-submitter-teardown', flush=True)\n")
        if stop:
            payload += ("import os,time\n"
                        "stamp=time.strftime('%FT%TZ',time.gmtime())\n"
                        "with open(os.environ['BALOOT_LOADGOV_LOG'],'a') as journal:\n"
                        " journal.write(stamp+f' STOP load=21.0 roots=[{os.getpid()}] pids=1 :: detached\\n')\n"
                        " journal.write(stamp+' RESUME 1 pids (load=13.0)\\n')\n")
        witness = self.root / 'witness.pid'
        same_group = ("import os,signal\nfrom pathlib import Path\n"
                      f"Path({str(witness)!r}).write_text(str(os.getpid()))\n"
                      "signal.pause()\n")
        shell = shlex.join([sys.executable, '-B', '-c', same_group]) + ' </dev/null >/dev/null 2>&1 &\n'
        other_group = self.root / 'other-group.pid'
        if mode == 'session':
            separate = same_group.replace('import os,signal', 'import os,signal; os.setpgrp()').replace(str(witness), str(other_group))
            shell += shlex.join([sys.executable, '-B', '-c', separate]) + ' </dev/null >/dev/null 2>&1 &\n'
        shell += '"$@"\nrc=$?\nexit "$rc"\n'
        submitter = subprocess.Popen(['bash', '-c', shell, 'submitter', str(self.script),
                                      'submit', sys.executable, '-B', '-c', payload],
                                     env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, start_new_session=True)
        output, errors = submitter.communicate(timeout=8)
        self.assertEqual(submitter.returncode, 0, output + errors)
        job_id = output.split('job_id=', 1)[1].splitlines()[0]
        job = self.root / 'jobs' / ('job-' + job_id)
        worker = int((job / 'pid').read_text())
        self.wait_for(witness.exists, 'submitter group witness did not start')
        if mode == 'session':
            self.wait_for(other_group.exists, 'second process group did not start')
        self.wait_for((job / 'slot-waiting').exists if queued else ready.exists,
                      'job must be blocked before teardown')
        before = self.members(submitter.pid)
        self.assertTrue(before, 'teardown must signal a real surviving submitter group')
        self.assertNotEqual(submitter.pid, os.getsid(0))
        if mode == 'pgrp':
            targets = [r for r in before if r['pgrp'] == submitter.pid]
            self.assertTrue(targets)
            os.killpg(submitter.pid, signal.SIGKILL)
        else:
            self.assertGreaterEqual(len({r['pgrp'] for r in before}), 2)
            targets = before
            # Linux has no kill-session syscall: signal every process in this
            # fixture's session, including processes in its other group.
            for record in targets:
                os.kill(record['pid'], signal.SIGKILL)
        self.evidence.update(mode=mode, queued=queued, capacity=capacity,
                             submitter_pid=submitter.pid, worker_pid=worker,
                             before=before, signalled=targets)
        for record in targets:
            try:
                os.waitpid(record['pid'], 0)
            except ChildProcessError:
                pass
        if queued:
            self.assertFalse(ready.exists(), 'queued job bypassed occupied slots')
            for stream in locks:
                stream.close()
        os.write(release, b'1')
        waited = subprocess.run([str(self.script), 'wait', job_id], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.evidence.update(wait_exit=waited.returncode, wait_output=waited.stdout + waited.stderr)
        (self.root / 'teardown-evidence.json').write_text(json.dumps(self.evidence, indent=2) + '\n')
        self.assertEqual(waited.returncode, 75 if stop else 0, waited.stdout + waited.stderr)
        receipt = json.loads((job / 'receipt.json').read_text())
        self.assertEqual(receipt['validity'], 'INVALID_SUSPENDED' if stop else 'VALID')
        self.assertEqual(receipt['evidence_eligible'], not stop)
        self.assertIn('survived-submitter-teardown', waited.stdout)
        self.assertEqual(worker, receipt['worker_pid'], 'completion and observation must have the tracked PID')
        reference = receipt['slot_ownership']['reference']
        self.assertEqual(reference['holder_pid'], worker)
        self.assertEqual(reference['holder_session'], worker, 'credential must record the detached session')
        self.assertEqual(receipt['slot_ownership']['reference_session'], worker)
        self.assertTrue(receipt['process_tree'])
        self.assertIn('sha256', receipt['loadgov_log_range'])
        self.assertTrue(receipt['end_utc'])
        return receipt

    def test_running_survives_submitter_process_group_teardown(self):
        self.teardown_submission('pgrp')

    def test_running_survives_submitter_session_teardown(self):
        self.teardown_submission('session')

    def test_queued_survives_submitter_process_group_teardown_one_slot(self):
        self.teardown_submission('pgrp', queued=True, capacity=1)

    def test_queued_survives_submitter_session_teardown_two_slots(self):
        self.teardown_submission('session', queued=True)

    def test_detached_worker_still_records_stop_window(self):
        receipt = self.teardown_submission('session', stop=True)
        self.assertTrue(receipt['suspended_intervals'])
        self.assertEqual(receipt['raw_exit_code'], 0)

    def test_detached_independent_root_waits_for_the_single_configured_slot(self):
        (self.root / '.heavy-slots').write_text('1\n')
        owner, log, _, release = self.fixture.hold_root()
        marker = self.root / 'independent.started'
        submitted = subprocess.run([str(self.script), 'submit', sys.executable, '-c',
                                    f'from pathlib import Path; Path({str(marker)!r}).touch()'],
                                   env=self.env, capture_output=True, text=True, timeout=8)
        self.assertEqual(submitted.returncode, 0, submitted.stdout + submitted.stderr)
        job_id = submitted.stdout.split('job_id=', 1)[1].splitlines()[0]
        job = self.root / 'jobs' / ('job-' + job_id)
        self.wait_for((job / 'slot-waiting').exists, 'independent root did not wait for the single slot')
        self.assertFalse(marker.exists())
        self.assertFalse((self.root / 'lock-2.lock').exists(), 'one-slot setting must not open slot 2')
        release.touch()
        self.assertEqual(self.fixture.wait_process(owner, log)[0], 0)
        waited = subprocess.run([str(self.script), 'wait', job_id], env=self.env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(waited.returncode, 0, waited.stdout + waited.stderr)
        receipt = json.loads((job / 'receipt.json').read_text())
        self.assertEqual(receipt['slot'], 1)
        self.assertEqual(receipt['slot_ownership']['mode'], 'acquired')
        self.assertEqual(receipt['validity'], 'VALID')

    def test_async_forged_and_dead_holder_tokens_finish_refused(self):
        owner, log, info, release = self.fixture.hold_root()
        release.touch()
        self.assertEqual(self.fixture.wait_process(owner, log)[0], 0)
        for token in ('forged-not-a-live-slot', info['token']):
            with self.subTest(token=token):
                submitted = subprocess.run([str(self.script), 'submit', sys.executable, '-c',
                                            "print('MUST-NOT-EXECUTE')"],
                                           env={**self.env, 'HEAVY_SLOT_TOKEN': token},
                                           capture_output=True, text=True, timeout=8)
                self.assertEqual(submitted.returncode, 0, submitted.stderr)
                job_id = submitted.stdout.split('job_id=', 1)[1].splitlines()[0]
                waited = subprocess.run([str(self.script), 'wait', job_id], env=self.env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(waited.returncode, 76, waited.stdout + waited.stderr)
                receipt = json.loads((self.root / 'jobs' / ('job-' + job_id) / 'receipt.json').read_text())
                self.assertEqual(receipt['slot_ownership']['mode'], 'refused')
                self.assertIsNone(receipt['child_exit_code'])
                self.assertFalse(receipt['evidence_eligible'])


if __name__ == '__main__':
    unittest.main()
