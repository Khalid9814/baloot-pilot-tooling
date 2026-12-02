"""Regression tests for bounded and redacted pilot failure causes."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAILURE_TAIL = ROOT / 'sup/engine/failure_tail.py'
ADMISSION = ROOT / 'sup/engine/tooling_admission.py'


def load_tail():
    spec = importlib.util.spec_from_file_location('failure_tail_test', FAILURE_TAIL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FailureTail(unittest.TestCase):
    def setUp(self):
        self.tail = load_tail()

    def test_long_output_keeps_head_and_tail(self):
        result = self.tail.excerpt('H' * 125 + 'T' * 600 + 'CAUSE-MARKER')
        self.assertEqual(len(result), 500)
        self.assertEqual(result[125:130], ' ... ')
        self.assertTrue(result.startswith('H' * 125))
        self.assertIn('CAUSE-MARKER', result)
        self.assertTrue(result.endswith('T' * 358 + 'CAUSE-MARKER'))

    def test_cap_boundary_exact_500_unchanged_501_cut(self):
        exact = 'x' * 500
        self.assertEqual(self.tail.excerpt(exact), exact)
        self.assertEqual(len(self.tail.excerpt(exact + 'x')), 500)

    def test_secret_redaction_precedes_cut(self):
        secret = 'ghp_' + 'a' * 36
        result = self.tail.excerpt('x' * 100 + ' ' + secret + ' ' + 'x' * 400)
        self.assertNotIn('ghp_', result)
        self.assertIn('[redacted]', result)

    def test_token_shaped_remainder_is_redacted_exactly(self):
        remainder = 'AbCdEf0123456789_-GhIjKlMnOpQrStUvWxYz'
        self.assertEqual(self.tail.excerpt(remainder), '[redacted]')

    def test_open_pem_block_is_redacted_exactly(self):
        partial_pem = (
            '-----BEGIN RSA PRIVATE KEY-----\n'
            + 'A' * 64 + '\n'
            + 'B' * 64
        )
        self.assertEqual(self.tail.excerpt(partial_pem), '[redacted]')

    def test_truncated_secret_records_are_dropped_at_every_token_offset(self):
        secrets = (
            b'ghp_' + b'a' * 36,
            b'github_pat_' + b'a' * 60,
            b'sk-' + b'a' * 40,
            b'AKIA' + b'A' * 16,
            b'eyJ' + b'a' * 8 + b'.' + b'b' * 8 + b'.' + b'c' * 16,
            b'xoxb-' + b'a' * 20,
        )
        for secret in secrets:
            for offset in range(1, len(secret)):
                with self.subTest(secret=secret[:12], offset=offset):
                    result = self.tail.excerpt(self.read_boundary_record(secret, offset))
                    self.assertEqual(result, 'SAFE')

    def test_truncated_pem_records_are_dropped_at_every_key_offset(self):
        secret = (
            b'-----BEGIN RSA PRIVATE KEY-----\n'
            + b'A' * 64 + b'\n'
            + b'B' * 64 + b'\n'
            + b'-----END RSA PRIVATE KEY-----'
        )
        for offset in range(1, len(secret)):
            with self.subTest(offset=offset):
                result = self.tail.excerpt(self.read_boundary_record(secret, offset))
                self.assertEqual(result, 'SAFE')

    def read_boundary_record(self, secret, offset):
        suffix = b'\nSAFE'
        prefix_length = self.tail.READ_LIMIT - offset - len(suffix)
        self.assertGreater(prefix_length, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'log'
            path.write_bytes(b'x' * prefix_length + secret + suffix)
            return self.tail.read_tail(path, drop_partial=True)

    def test_controls_mentions_and_backticks_are_neutralized(self):
        result = self.tail.excerpt('a\nb `code` @owner\x00z\u200b')
        self.assertNotIn('`', result)
        self.assertNotIn('\n', result)
        self.assertNotIn('@owner', result)
        self.assertIn("'code'", result)
        self.assertIn('\u200b', result)

    def test_invalid_utf8_empty_and_nonregular_input(self):
        self.assertEqual(self.tail.excerpt(b'bad\xff'), 'bad�')
        self.assertEqual(self.tail.excerpt(b''), '(no output)')
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.tail.read_tail(directory), b'')

    def test_read_tail_is_bounded_and_refuses_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'log'
            path.write_bytes(b'a' * (self.tail.READ_LIMIT + 10))
            self.assertEqual(self.tail.read_tail(path), b'a' * self.tail.READ_LIMIT)
            link = Path(directory) / 'link'
            link.symlink_to(path)
            self.assertEqual(self.tail.read_tail(link), b'')

    def test_cli_stdin_tail(self):
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(FAILURE_TAIL), '-'],
            input=b'x' * 600 + b'CAUSE-END', stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env={**os.environ, 'PYTHONPATH': ''}, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'CAUSE-END', result.stdout)

    def test_cli_drops_truncated_stdin_record(self):
        prefix = b'CAUSE\n'
        secret = b'ghp_' + b'a' * 36
        partial = secret[:-1]
        filler_length = self.tail.READ_LIMIT - len(prefix) - len(partial)
        data = prefix + b'x' * filler_length + partial
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(FAILURE_TAIL), '-'],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'PYTHONPATH': ''}, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'CAUSE\n')


class AdmissionFailure(unittest.TestCase):
    def run_admission(self, *args):
        return subprocess.run(
            [sys.executable, '-I', '-B', str(ADMISSION), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'PYTHONPATH': ''}, check=False,
        )

    def test_value_error_prints_one_line_without_traceback(self):
        result = self.run_admission('prompt', '/definitely/missing/plan.json')
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(b'Traceback', result.stderr)
        self.assertIn(b'No such file', result.stderr)
        self.assertEqual(result.stderr.count(b'\n'), 1)

    def test_tail_action_is_available(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'output'
            path.write_text('cause-marker')
            result = self.run_admission('tail', str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'cause-marker', result.stdout)

    def test_swallowed_github_error_is_reported_and_label_stays_pinned(self):
        with tempfile.TemporaryDirectory() as directory:
            gh = Path(directory) / 'gh'
            gh.write_text('#!/bin/sh\necho remote-cause >&2\nexit 1\n')
            gh.chmod(0o755)
            env = {**os.environ, 'PATH': directory + os.pathsep + os.environ['PATH'],
                   'PYTHONPATH': ''}
            result = subprocess.run(
                [sys.executable, '-I', '-B', str(ADMISSION), 'repair-request',
                 '7', 'example/repo', str(Path(directory) / 'body')],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'cause: remote-cause', result.stderr)
        self.assertIn(b'cannot read repair admission', result.stderr)


class CallerWiring(unittest.TestCase):
    def test_issue_sites_use_tail_and_gate_output_is_preserved(self):
        shell = (ROOT / 'sup/engine/tooling-pilot.sh').read_text()
        needsfix = (ROOT / 'sup/engine/needsfix.sh').read_text()
        self.assertNotIn('head -c 500', shell)
        self.assertNotIn('head -c 500', needsfix)
        for marker in ('required-issue.txt', 'required-plan.txt', 'import-gate.txt',
                       'plan-codex.log', 'codex.log', 'push.err', 'publish.err'):
            with self.subTest(marker=marker):
                self.assertIn(marker, shell)
        self.assertIn('admission tail "$GATE"', shell)
        self.assertIn('failure_tail.py', needsfix)


if __name__ == '__main__':
    unittest.main()
