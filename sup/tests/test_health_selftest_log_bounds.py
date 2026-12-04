"""B15-96: bounded self-test log evidence."""
import hashlib
import errno
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import health_invariants as health
import primary_evidence

LIMIT = 8388608
GENERATION = '1' * 64


class SelftestLogBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.generation = patch.object(primary_evidence, 'tooling_generation', return_value=GENERATION)
        self.generation.start()
        self.addCleanup(self.generation.stop)
        self.now = time.time() - 10000

    def begin(self, content=b'ok'):
        health.selftest_transition(self.state, 'begin', now=self.now)
        row = health.selftest_record(self.state)
        (self.state / row['attempt']['log']).write_bytes(content)
        return row

    def finish(self, content=b'ok'):
        self.begin(content)
        return health.selftest_transition(self.state, 'finish', 0, self.now + 1)

    def pass_row(self, content=b'ok'):
        self.finish(content)
        return health.selftest_record(self.state)

    def refusal(self, path, expected):
        row = self.begin()
        target = self.state / row['attempt']['log']
        target.unlink()
        path(target)
        receipt_path = self.state / 'selftest-receipts.json'
        before = receipt_path.read_bytes()
        from pr_lifecycle import save as original_save
        with patch('pr_lifecycle.save', wraps=original_save) as save:
            with self.assertRaises(expected[0]) as error:
                result = []

                def finish():
                    try:
                        health.selftest_transition(self.state, 'finish', 0, self.now + 1)
                    except Exception as caught:
                        result.append(caught)

                thread = threading.Thread(target=finish, daemon=True)
                thread.start()
                thread.join(2)
                self.assertFalse(thread.is_alive(), 'FIFO read did not finish within 2 seconds')
                if result:
                    raise result[0]
                self.fail('finish unexpectedly succeeded')
            expected_message = expected[1]
            if isinstance(expected_message, int):
                if expected[0] is IsADirectoryError:
                    expected_message = (
                        f"[Errno {expected_message}] {os.strerror(expected_message)}: "
                        f"{error.exception.filename}"
                    )
                else:
                    expected_message = (
                        f"[Errno {expected_message}] {os.strerror(expected_message)}: "
                        f"'{target.name}'"
                    )
            self.assertEqual(str(error.exception), expected_message)
            if len(expected) > 2:
                self.assertEqual(error.exception.errno, expected[2])
            save.assert_not_called()
        self.assertEqual(receipt_path.read_bytes(), before)
        self.assertEqual(stat.S_IMODE(receipt_path.stat().st_mode), 0o600)
        receipts = health.selftest_record(self.state)
        self.assertNotIn('last_pass', receipts)
        self.assertNotIn('completion', receipts)

    def test_finish_log_exact_cap_is_accepted(self):
        self.finish(b'x' * LIMIT)

    def test_finish_log_cap_plus_one_refuses(self):
        self.refusal(
            lambda p: p.write_bytes(b'x' * (LIMIT + 1)),
            (ValueError, 'report input is nonregular or oversized'),
        )

    def test_finish_log_symlink_refuses(self):
        other = self.state / 'other'
        other.write_bytes(b'ok')
        self.refusal(
            lambda p: p.symlink_to(other),
            (OSError, errno.ELOOP, errno.ELOOP),
        )

    def test_finish_log_dangling_symlink_refuses(self):
        self.refusal(
            lambda p: p.symlink_to(self.state / 'missing'),
            (OSError, errno.ELOOP, errno.ELOOP),
        )

    def test_finish_log_directory_refuses(self):
        self.refusal(
            lambda p: p.mkdir(),
            (IsADirectoryError, errno.EISDIR, errno.EISDIR),
        )

    def test_finish_log_fifo_refuses_without_blocking(self):
        self.refusal(
            lambda p: os.mkfifo(p),
            (ValueError, 'report input is nonregular or oversized'),
        )

    def test_missing_finish_log_remains_refused(self):
        self.refusal(
            lambda p: None,
            (FileNotFoundError, errno.ENOENT, errno.ENOENT),
        )

    def test_finish_limit_is_8388608_literal(self):
        self.assertIn('8388608', Path(health.__file__).with_name('health_parts').joinpath('selftest.py').read_text())

    def test_pass_log_exact_cap_is_healthy(self):
        self.pass_row(b'x' * LIMIT)
        self.assertEqual(health.selftest_alerts(self.state, self.now + 2, GENERATION), {})

    def pass_refusal(self, create, content=b'ok'):
        row = self.pass_row(content)
        path = self.state / row['last_pass']['log']
        path.unlink()
        create(path)
        expected = {
            'selftest': (
                'CRIT',
                'pilot self-test PASS log changed or missing; same-generation PASS required',
            ),
        }
        results = []
        thread = threading.Thread(
            target=lambda: results.append(
                health.selftest_alerts(self.state, self.now + 2, GENERATION)
            ),
            daemon=True,
        )
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive(), 'PASS FIFO read did not finish within 2 seconds')
        self.assertEqual(results, [expected])

    def test_pass_log_cap_plus_one_self_heals(self):
        row = self.pass_row()
        content = b'x' * (LIMIT + 1)
        (self.state / row['last_pass']['log']).write_bytes(content)
        self.set_pass_digest(hashlib.sha256(content).hexdigest())
        expected = {
            'selftest': (
                'CRIT',
                'pilot self-test PASS log changed or missing; same-generation PASS required',
            ),
        }
        self.assertEqual(health.selftest_alerts(self.state, self.now + 2, GENERATION), expected)

    def set_pass_digest(self, digest):
        path = self.state / 'selftest-receipts.json'
        receipts = health.selftest_record(self.state)
        receipts['last_pass']['log_sha256'] = digest
        path.write_text(json.dumps(receipts))

    def test_pass_log_symlink_self_heals(self):
        target = self.state / 'matching-target'
        target.write_bytes(b'ok')
        self.pass_refusal(lambda p: p.symlink_to(target))

    def test_pass_log_dangling_symlink_self_heals(self):
        self.pass_refusal(lambda p: p.symlink_to(self.state / 'missing'))

    def test_pass_log_directory_self_heals(self):
        self.pass_refusal(lambda p: p.mkdir(), content=b'')

    def test_pass_log_fifo_self_heals_without_blocking(self):
        self.pass_refusal(lambda p: os.mkfifo(p))

    def test_retained_pass_resolves_symlinked_state_ancestor(self):
        self.pass_row()
        link = self.state.parent / (self.state.name + '-retained-link')
        link.symlink_to(self.state)
        self.assertEqual(health.selftest_alerts(link, self.now + 2, GENERATION), {})

    def test_absent_pass_record_remains_no_pass(self):
        message = health.selftest_alerts(self.state, self.now, GENERATION)['selftest'][1]
        self.assertIn('no verified PASS', message)

    def test_pass_limit_is_8388608_literal(self):
        source = Path(health.__file__).with_name('health_parts').joinpath('selftest.py').read_text()
        self.assertGreaterEqual(source.count('8388608'), 2)

    def test_symlinked_state_ancestor_remains_supported(self):
        link = self.state.parent / (self.state.name + '-link')
        link.symlink_to(self.state)
        health.selftest_transition(link, 'begin', now=self.now)
        row = health.selftest_record(link)
        (link / row['attempt']['log']).write_bytes(b'ok')
        health.selftest_transition(link, 'finish', 0, self.now + 1)

    def test_relative_state_path_is_supported(self):
        cwd = Path.cwd()
        try:
            os.chdir(self.state.parent)
            relative = Path(self.state.name)
            health.selftest_transition(relative, 'begin', now=self.now)
            row = health.selftest_record(relative)
            (relative / row['attempt']['log']).write_bytes(b'ok')
            health.selftest_transition(relative, 'finish', 0, self.now + 1)
        finally:
            os.chdir(cwd)

    def test_decision_uses_captured_log_bytes(self):
        self.begin(b'A')
        row = health.selftest_record(self.state)
        target = self.state / row['attempt']['log']
        from health_parts import submitted_reports
        original = submitted_reports.read_regular
        def capture(root, path, limit):
            raw = original(root, path, limit)
            (self.state / path).write_bytes(b'B')
            return raw
        with patch.object(submitted_reports, 'read_regular', side_effect=capture):
            health.selftest_transition(self.state, 'finish', 0, self.now + 1)
        actual = health.selftest_record(self.state)['last_pass']['log_sha256']
        self.assertEqual(actual, hashlib.sha256(b'A').hexdigest())

    def test_finish_publishes_completion_before_receipt(self):
        self.begin()
        from pr_lifecycle import save
        calls = []
        def record(path, value, durable=False):
            calls.append(Path(path).name)
            return save(path, value, durable=durable)
        with patch('pr_lifecycle.save', side_effect=record):
            health.selftest_transition(self.state, 'finish', 0, self.now + 1)
        attempt = health.selftest_record(self.state)['attempt']['id'] + '.json'
        self.assertEqual(calls, [attempt, 'selftest-receipts.json'])

    def run_cli(self, action, *args):
        root = Path(__file__).resolve().parents[2]
        command = [
            sys.executable,
            '-B',
            str(root / 'sup' / 'health_invariants.py'),
            '--state',
            str(self.state),
            '--selftest',
            action,
            *args,
        ]
        return subprocess.run(
            command,
            cwd=root,
            env={'PATH': os.environ.get('PATH', ''), 'HOME': self.tmp.name, 'LANG': 'C.UTF-8'},
            capture_output=True,
            text=True,
            timeout=15,
        )

    def cli_pass(self, content=b'ok'):
        started = self.run_cli('begin')
        self.assertEqual(started.returncode, 0, started.stderr)
        log_path = Path(started.stdout.strip())
        log_path.write_bytes(content)
        finished = self.run_cli('finish', '--rc', '0')
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return log_path

    def age_cli_pass(self, seconds=1801):
        receipt_path = self.state / 'selftest-receipts.json'
        receipts = json.loads(receipt_path.read_text())
        receipts['last_pass']['at'] -= seconds
        receipts['completion']['at'] -= seconds
        receipt_path.write_text(json.dumps(receipts))

    def test_cli_due_returns_one_for_recent_same_generation_pass(self):
        self.cli_pass()
        result = self.run_cli('due')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, '', ''))

    def assert_cli_due_zero_after_1800_with(self, kind):
        log_path = self.cli_pass()
        if kind == 'symlink':
            target = self.state / 'replacement'
            target.write_bytes(b'ok')
            log_path.unlink()
            log_path.symlink_to(target)
        else:
            log_path.write_bytes(b'x' * (LIMIT + 1))
        self.age_cli_pass()
        result = self.run_cli('due')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))

    def test_cli_due_returns_zero_after_1800_seconds_for_symlink(self):
        self.assert_cli_due_zero_after_1800_with('symlink')

    def test_cli_due_returns_zero_after_1800_seconds_for_oversized_log(self):
        self.assert_cli_due_zero_after_1800_with('oversized')

    def test_cli_due_missing_pass_log_returns_scheduling_unknown(self):
        log_path = self.cli_pass()
        log_path.unlink()
        result = self.run_cli('due')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            "selftest scheduling unknown: [Errno 2] No such file or directory: "
            f"'{log_path.name}'\n",
        )

    def test_cli_health_reports_missing_pass_log_as_observation_unknown(self):
        log_path = self.cli_pass()
        log_path.unlink()
        result = self.run_cli('health')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(
            result.stdout,
            "CRIT selftest: pilot self-test observation unknown: [Errno 2] "
            f"No such file or directory: '{log_path.name}'\n",
        )
        self.assertEqual(result.stderr, '')
