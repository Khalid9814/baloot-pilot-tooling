"""Regression tests for bounded and redacted pilot failure causes."""
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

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
        formats = self.tail._secret_formats()
        patcher = patch.object(self.tail, '_secret_formats', return_value=formats)
        patcher.start()
        self.addCleanup(patcher.stop)
        boundary_dir = tempfile.TemporaryDirectory()
        self.addCleanup(boundary_dir.cleanup)
        self.boundary_path = Path(boundary_dir.name) / 'log'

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

    def test_token_remainder_thresholds_and_boundaries_are_exact(self):
        redacted = 'AbCdEf0123456789_-Gh'
        not_diverse = 'A' * 10 + 'bcdefghijk'
        too_short = 'AbCdEf012345678'
        four_symbols = 'AbCd' * 5
        self.assertEqual(self.tail.excerpt(redacted), '[redacted]')
        self.assertEqual(self.tail.excerpt(four_symbols), '[redacted]')
        self.assertEqual(self.tail.excerpt(not_diverse), not_diverse)
        self.assertEqual(self.tail.excerpt(too_short), too_short)
        left_run = 'A' * 30 + redacted
        right_run = redacted + 'A' * 30
        self.assertEqual(self.tail.excerpt(left_run), left_run)
        self.assertEqual(self.tail.excerpt(right_run), right_run)

    def test_open_pem_block_is_redacted_exactly(self):
        partial_pem = (
            '-----BEGIN RSA PRIVATE KEY-----\n'
            + 'A' * 64 + '\n'
            + 'B' * 64
        )
        self.assertEqual(self.tail.excerpt(partial_pem), '[redacted]')

    def test_pem_shapes_are_redacted_by_matching_delimiters(self):
        labels = (
            'RSA PRIVATE KEY',
            'EC PRIVATE KEY',
            'OPENSSH PRIVATE KEY',
            'ENCRYPTED PRIVATE KEY',
            'PRIVATE KEY',
        )
        for label in labels:
            for newline in ('\n', '\r\n'):
                with self.subTest(label=label, newline=repr(newline)):
                    body = 'A' * 64 + newline + newline + 'Zm9vYg=='
                    block = (
                        f'-----BEGIN {label}-----{newline}'
                        f'{body}{newline}-----END {label}-----'
                    )
                    self.assertEqual(
                        self.tail.excerpt('before ' + block + ' after'),
                        'before [redacted] after',
                    )

    def test_open_and_multiple_pem_blocks_are_redacted_exactly(self):
        open_block = '-----BEGIN PRIVATE KEY-----\r\nZm9vYg=='
        complete_block = (
            '-----BEGIN DSA PRIVATE KEY-----\nshort\n'
            '-----END DSA PRIVATE KEY-----'
        )
        self.assertEqual(self.tail.excerpt('left ' + open_block), 'left [redacted]')
        self.assertEqual(
            self.tail.excerpt(complete_block + ' middle ' + open_block),
            '[redacted] middle [redacted]',
        )

    def test_pem_boundary_offsets_mask_partial_and_complete_blocks(self):
        label = 'RSA PRIVATE KEY'
        secret = (
            f'-----BEGIN {label}-----\n'
            + ('A' * 64 + '\n') * 12
            + 'Zm9vYg==\n'
            + f'-----END {label}-----'
        ).encode()
        for offset in range(-200, 201):
            with self.subTest(offset=offset):
                result = self.tail.excerpt(self.read_boundary_record(secret, offset))
                expected = '[redacted] SAFE' if offset < 0 else 'SAFE'
                self.assertEqual(result, expected)

    def test_truncated_pem_body_remainder_is_redacted_exactly(self):
        for body in (b'A' * 64, b'Zm9vYg==', b''):
            with self.subTest(body_length=len(body)):
                data = body + b'\n-----END RSA PRIVATE KEY-----\nSAFE'
                redacted = self.tail._redact_leading_pem_remainder(data)
                self.assertEqual(self.tail.excerpt(redacted), 'SAFE')
        self.assertEqual(
            self.tail._redact_leading_pem_remainder(b'Zm9vYg=='),
            b'',
        )

    def test_truncated_open_pem_has_no_leak_at_every_boundary_offset(self):
        secret = (
            b'-----BEGIN ENCRYPTED PRIVATE KEY-----\r\n'
            + (b'A' * 64 + b'\r\n') * 12
            + b'Zm9vYg=='
        )
        for offset in range(-200, 201):
            with self.subTest(offset=offset):
                result = self.tail.excerpt(self.read_boundary_record(secret, offset))
                expected = '[redacted]' if offset < 0 else '(no output)'
                self.assertEqual(result, expected)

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

    def test_long_token_outputs_are_exact_at_every_boundary_offset(self):
        secret = b'github_pat_' + b'A' * 240
        for offset in range(-200, 201):
            with self.subTest(offset=offset):
                result = self.tail.excerpt(self.read_boundary_record(secret, offset))
                expected = '[redacted] SAFE' if offset < 0 else 'SAFE'
                self.assertEqual(result, expected)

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
        padding_length = self.tail.READ_LIMIT + offset - len(secret) - len(suffix)
        self.assertGreater(padding_length, 0)
        suffix += b' ' * padding_length
        self.boundary_path.write_bytes(b'x' * 255 + b'\n' + secret + suffix)
        return self.tail.read_tail(self.boundary_path, drop_partial=True)

    def test_controls_mentions_and_backticks_are_neutralized(self):
        result = self.tail.excerpt('a\nb `code` @owner\x00z\u200b')
        self.assertNotIn('`', result)
        self.assertNotIn('\n', result)
        self.assertNotIn('@owner', result)
        self.assertIn("'code'", result)
        self.assertIn('\u200b', result)
        self.assertEqual(self.tail.excerpt('x@owner'), 'x@owner')
        self.assertEqual(self.tail.excerpt(' @owner'), '@\u200bowner')
        self.assertEqual(self.tail.excerpt('x\u200by'), 'x\u200by')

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

    def test_read_tail_default_keeps_leading_partial_record(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'log'
            path.write_bytes(b'a' * (65536 + 4))
            self.assertEqual(self.tail.read_tail(path), b'a' * 65536)

    def test_read_tail_drops_only_partial_leading_record_when_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'log'
            path.write_bytes(b'partial\n' + b'keep\n' + b'x' * 65530)
            result = self.tail.read_tail(path, drop_partial=True)
        self.assertEqual(result, b'keep\n' + b'x' * 65530)

    def test_nonregular_mode_refuses_data_and_fifo_read_never_blocks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'log'
            path.write_bytes(b'kept only for the regular-file branch')
            with patch.object(self.tail.stat, 'S_ISREG', return_value=False):
                self.assertEqual(self.tail.read_tail(path), b'')
            fifo = Path(directory) / 'fifo'
            os.mkfifo(fifo)
            source = (
                'import importlib.util,sys\n'
                'spec=importlib.util.spec_from_file_location("tail",sys.argv[1])\n'
                'module=importlib.util.module_from_spec(spec)\n'
                'spec.loader.exec_module(module)\n'
                'sys.stdout.buffer.write(module.read_tail(sys.argv[2]))\n'
            )
            result = subprocess.run(
                [sys.executable, '-I', '-B', '-c', source, str(FAILURE_TAIL), str(fifo)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=2, check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'')

    def test_report_cause_omits_blank_and_formats_nonblank_exactly(self):
        blank_error = io.StringIO()
        with redirect_stderr(blank_error):
            self.tail.report_cause(b' \n\t')
        self.assertEqual(blank_error.getvalue(), '')
        cause_error = io.StringIO()
        with redirect_stderr(cause_error):
            self.tail.report_cause(b'cause')
        self.assertEqual(cause_error.getvalue(), 'cause: cause\n')

    def test_exact_read_limit_preserves_first_line_and_partial_line_is_dropped(self):
        self.assertEqual(self.tail.READ_LIMIT, 65536)
        data = b'KEEP\n' + b'x' * (65536 - 5)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'exact'
            path.write_bytes(data)
            self.assertEqual(self.tail.read_tail(path, drop_partial=True), data)
        self.assertEqual(self.tail._drop_partial_line(data, leading=False), b'KEEP\n')
        self.assertEqual(self.tail._drop_partial_line(b'partial', leading=True), b'')
        self.assertEqual(self.tail._drop_partial_line(b'\nKEEP', leading=True), b'KEEP')
        self.assertEqual(self.tail._drop_partial_line(b'KEEP\n', leading=False), b'KEEP\n')

    def test_partial_line_helper_uses_first_and_last_newline_by_direction(self):
        data = b'broken\nkeep\nalso-keep\nlast-partial'
        self.assertEqual(
            self.tail._drop_partial_line(data, leading=True),
            b'keep\nalso-keep\nlast-partial',
        )
        self.assertEqual(
            self.tail._drop_partial_line(data, leading=False),
            b'broken\nkeep\nalso-keep\n',
        )
        self.assertEqual(self.tail._drop_partial_line(b'\nKEEP', leading=False), b'\n')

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

    def test_cli_exact_stdin_limit_drops_only_unterminated_last_record(self):
        data = b'CAUSE\n' + b'x' * (65536 - 6)
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(FAILURE_TAIL), '-'],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'PYTHONPATH': ''}, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'CAUSE\n')

    def test_cli_stdin_read_is_bounded_at_literal_limit(self):
        data = b'CAUSE\n' + b'x' * 65536 + b'TAIL-MARKER'
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(FAILURE_TAIL), '-'],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, 'PYTHONPATH': ''}, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'CAUSE\n')

    def test_cli_joins_file_tails_with_newline(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / 'first'
            second = Path(directory) / 'second'
            first.write_bytes(b'one')
            second.write_bytes(b'two')
            result = subprocess.run(
                [sys.executable, '-I', '-B', str(FAILURE_TAIL), str(first), str(second)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env={**os.environ, 'PYTHONPATH': ''}, check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'one two\n')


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
        self.assertIn('read_tail(path, drop_partial=True)', (ROOT / 'sup/engine/failure_tail.py').read_text())
        self.assertIn(
            '"$ENGINE/sup/engine/failure_tail.py" "$RUNS/needs-fix-$pr-check.txt"',
            needsfix,
        )
        admission = (ROOT / 'sup/engine/tooling_admission.py').read_text()
        for call in (
            '_load_failure_tail().main(argv[3:])',
            '_load_failure_tail().report_cause(result.stderr.encode())',
            '_load_failure_tail().report_cause(result.stderr)',
            '_load_failure_tail().report_cause(created.stderr)',
            '_load_failure_tail().report_cause(viewed.stderr)',
            '_load_failure_tail().excerpt(str(error))',
        ):
            with self.subTest(call=call):
                self.assertIn(call, admission)


if __name__ == '__main__':
    unittest.main()
