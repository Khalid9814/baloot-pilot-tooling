"""B15-96: bounded self-test log evidence."""
import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import sys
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
        with self.assertRaises(expected):
            health.selftest_transition(self.state, 'finish', 0, self.now + 1)
        receipts = health.selftest_record(self.state)
        self.assertNotIn('last_pass', receipts)
        self.assertNotIn('completion', receipts)

    def test_finish_log_exact_cap_is_accepted(self):
        self.finish(b'x' * LIMIT)

    def test_finish_log_cap_plus_one_refuses(self):
        with self.assertRaisesRegex(ValueError, 'nonregular or oversized'):
            self.finish(b'x' * (LIMIT + 1))
        self.assertNotIn('last_pass', health.selftest_record(self.state))

    def test_finish_log_symlink_refuses(self):
        other = self.state / 'other'
        other.write_bytes(b'ok')
        self.refusal(lambda p: p.symlink_to(other), OSError)

    def test_finish_log_dangling_symlink_refuses(self):
        self.refusal(lambda p: p.symlink_to(self.state / 'missing'), OSError)

    def test_finish_log_directory_refuses(self):
        self.refusal(lambda p: p.mkdir(), IsADirectoryError)

    def test_finish_log_fifo_refuses_without_blocking(self):
        self.refusal(lambda p: os.mkfifo(p), ValueError)

    def test_missing_finish_log_remains_refused(self):
        self.refusal(lambda p: None, FileNotFoundError)

    def test_finish_limit_is_8388608_literal(self):
        self.assertIn('8388608', Path(health.__file__).with_name('health_parts').joinpath('selftest.py').read_text())

    def test_pass_log_exact_cap_is_healthy(self):
        row = self.pass_row(b'x' * LIMIT)
        self.assertEqual(health.selftest_alerts(self.state, self.now + 2, GENERATION), {})

    def pass_refusal(self, create):
        row = self.pass_row()
        path = self.state / row['last_pass']['log']
        path.unlink()
        create(path)
        self.assertEqual(health.selftest_alerts(self.state, self.now + 2, GENERATION), {
            'selftest': ('CRIT', 'pilot self-test PASS log changed or missing; same-generation PASS required')})

    def test_pass_log_cap_plus_one_self_heals(self):
        row = self.pass_row()
        (self.state / row['last_pass']['log']).write_bytes(b'x' * (LIMIT + 1))
        self.assertEqual(health.selftest_alerts(self.state, self.now + 2, GENERATION), {
            'selftest': ('CRIT', 'pilot self-test PASS log changed or missing; same-generation PASS required')})

    def test_pass_log_symlink_self_heals(self):
        self.pass_refusal(lambda p: p.symlink_to(self.state / 'receipt'))

    def test_pass_log_dangling_symlink_self_heals(self):
        self.pass_refusal(lambda p: p.symlink_to(self.state / 'missing'))

    def test_pass_log_directory_self_heals(self):
        self.pass_refusal(lambda p: p.mkdir())

    def test_pass_log_fifo_self_heals_without_blocking(self):
        self.pass_refusal(lambda p: os.mkfifo(p))

    def test_absent_pass_record_remains_no_pass(self):
        self.assertIn('no verified PASS', health.selftest_alerts(self.state, self.now, GENERATION)['selftest'][1])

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
