"""Bounded admission and fallback snapshots for the real assembly CLI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup/author_selfcheck.py'
LIMIT = 65536
ROW = b'LIBRARY_ADMISSION: stable | module | exact\n'


class EvidenceBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.body = self.root / 'body.md'
        self.admission = self.root / 'admission.md'
        self.fallback = self.root / 'fallback.md'
        self.receipt = self.root / 'receipt.json'
        self.original_body = b'Original narrative\n'
        self.body.write_bytes(self.original_body)
        self.admission.write_bytes(ROW)
        self.fallback.write_bytes(b'NONE: fallback entry\n')

    def run_cli(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run(
            [sys.executable, '-B', str(CLI), '--assemble', str(self.body),
             str(self.admission), str(self.receipt), str(self.fallback)],
            env=env, capture_output=True, text=True, timeout=10)

    def refused(self, path, message):
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, message + '\n')
        self.assertEqual(self.body.read_bytes(), self.original_body)
        self.assertFalse(self.receipt.exists())
        return result

    def test_admission_at_limit_accepted(self):
        raw = ROW + b'x' * (LIMIT - len(ROW))
        self.admission.write_bytes(raw)
        result = self.run_cli()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertIn(raw, self.body.read_bytes())
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(self.admission.read_bytes(), raw)

    def test_oversized_admission_refuses_exactly(self):
        raw = ROW + b'x' * (LIMIT + 1 - len(ROW))
        self.admission.write_bytes(raw)
        self.refused(self.admission, 'body assembly refused: regular bounded repair record required: admission.md')
        self.assertEqual(self.admission.read_bytes(), raw)

    def test_missing_admission_uses_fallback(self):
        self.admission.unlink()
        result = self.run_cli()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertIn(b'NONE: fallback entry', self.body.read_bytes())
        self.assertTrue(self.receipt.is_file())

    def test_fallback_at_limit_accepted(self):
        self.admission.write_bytes(b'')
        raw = ROW + b'x' * (LIMIT - len(ROW))
        self.fallback.write_bytes(raw)
        result = self.run_cli()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertIn(ROW, self.body.read_bytes())
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(self.fallback.read_bytes(), raw)

    def test_oversized_selected_fallback_refuses_exactly(self):
        self.admission.write_bytes(b'')
        raw = ROW + b'x' * (LIMIT + 1 - len(ROW))
        self.fallback.write_bytes(raw)
        self.refused(self.fallback, 'body assembly refused: regular bounded repair record required: fallback.md')
        self.assertEqual(self.fallback.read_bytes(), raw)

    def test_oversized_fallback_ignored_when_admission_has_row(self):
        raw = b'x' * (LIMIT + 1)
        self.fallback.write_bytes(raw)
        result = self.run_cli()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(self.fallback.read_bytes(), raw)

    def test_missing_selected_fallback_refuses_exactly(self):
        self.admission.write_bytes(b'')
        self.fallback.unlink()
        self.refused(self.fallback,
                     f"body assembly refused: [Errno 2] No such file or directory: '{self.fallback}'")

    def test_directory_admission_refuses_exactly(self):
        self.admission.unlink()
        self.admission.mkdir()
        self.refused(self.admission, 'body assembly refused: regular bounded repair record required: admission.md')

    def test_fifo_admission_refuses_exactly(self):
        self.admission.unlink()
        os.mkfifo(self.admission)
        self.refused(self.admission, 'body assembly refused: regular bounded repair record required: admission.md')

    def test_directory_selected_fallback_refuses_exactly(self):
        self.admission.write_bytes(b'')
        self.fallback.unlink()
        self.fallback.mkdir()
        self.refused(self.fallback, 'body assembly refused: regular bounded repair record required: fallback.md')

    def test_fifo_selected_fallback_refuses_exactly(self):
        self.admission.write_bytes(b'')
        self.fallback.unlink()
        os.mkfifo(self.fallback)
        self.refused(self.fallback, 'body assembly refused: regular bounded repair record required: fallback.md')

    def test_symlinked_admission_refuses_exactly(self):
        target = self.root / 'external-admission.md'
        target.write_bytes(ROW)
        self.admission.unlink()
        self.admission.symlink_to(target)
        message = f"body assembly refused: [Errno 40] Too many levels of symbolic links: '{self.admission}'"
        self.refused(self.admission, message)
        self.assertEqual(target.read_bytes(), ROW)

    def test_symlinked_selected_fallback_refuses_exactly(self):
        self.admission.write_bytes(b'')
        target = self.root / 'external-fallback.md'
        target.write_bytes(ROW)
        self.fallback.unlink()
        self.fallback.symlink_to(target)
        message = f"body assembly refused: [Errno 40] Too many levels of symbolic links: '{self.fallback}'"
        self.refused(self.fallback, message)
        self.assertEqual(target.read_bytes(), ROW)


if __name__ == '__main__':
    unittest.main()
