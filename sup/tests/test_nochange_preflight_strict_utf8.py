"""Strict UTF-8 behavior for nochange_preflight evidence and inputs."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sup import nochange_preflight as ncp


SCRIPT = Path(ncp.__file__).resolve()
INVALID = "'utf-8' codec can't decode byte 0xff in position 4: invalid start byte"


class StrictUtf8Tests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.tmp_path = Path(self.temp_dir.name)

    def decode_error(self, callback, expected):
        with self.assertRaises(UnicodeDecodeError) as caught:
            callback()
        self.assertEqual(str(caught.exception), expected)

    def invalid(self, path):
        path.write_bytes(b'good\xffbad')
        self.decode_error(lambda: ncp.read(path), INVALID)

    def cli(self, evidence, extra=()):
        return subprocess.run(
            [sys.executable, '-B', str(SCRIPT), 'scope', str(evidence), *extra],
            capture_output=True,
            text=True,
            cwd=self.tmp_path,
            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'},
            check=False,
        )

    def test_invalid_utf8_refuses(self):
        self.invalid(self.tmp_path / 'evidence.txt')

    def test_invalid_utf8_errors_replace_refuses(self):
        self.invalid(self.tmp_path / 'evidence.txt')

    def test_invalid_utf8_errors_ignore_refuses(self):
        self.invalid(self.tmp_path / 'evidence.txt')

    def test_valid_utf8_twin_is_accepted(self):
        path = self.tmp_path / 'valid.txt'
        path.write_bytes('good café'.encode('utf-8'))
        self.assertEqual(ncp.read(path), 'good café')

    def test_read_requests_explicit_utf8(self):
        path = self.tmp_path / 'valid.txt'
        path.write_text('valid text', encoding='utf-8')
        original = Path.read_text
        calls = []

        def record_read_text(instance, *args, **kwargs):
            calls.append(kwargs)
            return original(instance, *args, **kwargs)

        with patch.object(Path, 'read_text', record_read_text):
            self.assertEqual(ncp.read(path), 'valid text')

        self.assertEqual(calls, [{'encoding': 'utf-8'}])

    def test_utf8_bom_text_is_preserved(self):
        path = self.tmp_path / 'bom.txt'
        path.write_bytes(b'\xef\xbb\xbftext')
        self.assertEqual(ncp.read(path), '\ufefftext')

    def test_empty_file_behavior_is_preserved(self):
        path = self.tmp_path / 'empty.txt'
        path.write_bytes(b'')
        self.assertEqual(ncp.read(path), '')

    def test_missing_path_behavior_is_preserved(self):
        self.assertEqual(ncp.read(self.tmp_path / 'missing.txt'), '')

    def test_dangling_symlink_behavior_is_preserved(self):
        link = self.tmp_path / 'dangling'
        link.symlink_to(self.tmp_path / 'missing-target')
        self.assertEqual(ncp.read(link), '')

    def test_fifo_behavior_is_preserved(self):
        fifo = self.tmp_path / 'pipe'
        os.mkfifo(fifo)
        result = subprocess.run(
            [
                sys.executable,
                '-B',
                '-c',
                'import sys\nfrom sup.nochange_preflight import read\n'
                'print(repr(read(sys.argv[1])))',
                str(fifo),
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "''\n")

    def test_existing_target_symlink_behavior_is_preserved(self):
        target = self.tmp_path / 'target.txt'
        target.write_text('target text', encoding='utf-8')
        link = self.tmp_path / 'link'
        link.symlink_to(target)
        self.assertEqual(ncp.read(link), 'target text')

    def test_baseline_plan_decode_refusal(self):
        log = self.tmp_path / 'full.log'
        log.write_bytes(b'good\xffbad')
        evidence = self.tmp_path / 'evidence.txt'
        evidence.write_text(
            f'Full log (read only the section you need): {log}\n',
            encoding='utf-8',
        )
        self.decode_error(lambda: ncp.baseline_plan(ncp.read(evidence)), INVALID)

    def test_main_invalid_utf8_refusal(self):
        evidence = self.tmp_path / 'evidence.txt'
        evidence.write_bytes(b'good\xffbad')
        result = self.cli(evidence)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.rstrip().endswith(f'UnicodeDecodeError: {INVALID}'))

        evidence.write_text('valid evidence', encoding='utf-8')
        packet = self.tmp_path / 'packet.txt'
        packet.write_bytes(b'x' * 33 + b'\xff')
        result = self.cli(evidence, ('--packet', str(packet)))
        self.assertEqual(result.returncode, 1)
        packet_error = (
            "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 33: "
            'invalid start byte'
        )
        self.assertTrue(result.stderr.rstrip().endswith(packet_error))

        packet.write_text(
            'EXPECTED_FILES: ["sup/nochange_preflight.py"]\n',
            encoding='utf-8',
        )
        guidance = self.tmp_path / 'guidance.txt'
        guidance.write_bytes(b'good\xffbad')
        result = self.cli(
            evidence,
            ('--packet', str(packet), '--guidance', str(guidance)),
        )
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.rstrip().endswith(f'UnicodeDecodeError: {INVALID}'))

    def test_full_log_over_65536_bytes_is_read_completely(self):
        path = self.tmp_path / 'full.log'
        expected = 'x' * 173951
        path.write_text(expected, encoding='utf-8')
        self.assertEqual(len(ncp.read(path)), len(expected))

    def test_full_log_over_65536_bytes_is_not_refused(self):
        path = self.tmp_path / 'full.log'
        path.write_text('x' * 173951, encoding='utf-8')
        self.assertTrue(ncp.read(path).endswith('x'))

    def test_crlf_and_cr_normalization_is_preserved(self):
        path = self.tmp_path / 'newlines.txt'
        path.write_bytes(b'one\r\ntwo\rthree')
        self.assertEqual(ncp.read(path), Path(path).read_text(encoding='utf-8'))
        self.assertEqual(ncp.read(path), 'one\ntwo\nthree')

    def test_directory_behavior_is_preserved(self):
        directory = self.tmp_path / 'directory'
        directory.mkdir()
        self.assertEqual(ncp.read(directory), '')
