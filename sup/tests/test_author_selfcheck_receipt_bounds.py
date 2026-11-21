"""Bounded receipt reads for the real author self-check assembly CLI."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup/author_selfcheck.py'
MAX_RECEIPT_BYTES = 64 * 1024


class ReceiptBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.body = self.root / 'body.md'
        self.admission = self.root / 'admission.md'
        self.fallback = self.root / 'fallback.md'
        self.receipt = self.root / 'receipt.json'
        self.admission.write_bytes(b'LIBRARY_ADMISSION: stable | module | exact\n')
        self.body.write_bytes(b'Existing complete narrative\n\n## LIBRARY_ADMISSION (pilot frozen record)\n\n'
                              b'LIBRARY_ADMISSION: stable | module | exact\n')
        self.fallback.write_bytes(b'NONE: fallback entry\n')
        self.assemble()

    def run_cli(self, timeout=10):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1',
                   PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(CLI), '--assemble', str(self.body),
                               str(self.admission), str(self.receipt), str(self.fallback)],
                              env=env, capture_output=True, text=True, timeout=timeout)

    def assemble(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result

    def assert_fresh_receipt(self):
        self.assertTrue(self.receipt.is_file())
        self.assertFalse(self.receipt.is_symlink())
        self.assertLess(self.receipt.stat().st_size, 1024)
        row = json.loads(self.receipt.read_bytes())
        self.assertIn('body_sha256', row)
        self.assertIn(b'LIBRARY_ADMISSION: stable | module | exact', self.body.read_bytes())

    def test_valid_matching_receipt_keeps_stable_bytes(self):
        row = json.loads(self.receipt.read_bytes())
        row['proposed_body_sha256'] = hashlib.sha256(b'original narrative before assembly').hexdigest()
        self.receipt.write_text(json.dumps(row, sort_keys=True) + '\n')
        body, receipt = self.body.read_bytes(), self.receipt.read_bytes()
        self.assemble()
        self.assertEqual(self.body.read_bytes(), body)
        self.assertEqual(self.receipt.read_bytes(), receipt)

    def test_mutation_no_size_bound_oversized_receipt(self):
        valid = self.receipt.read_bytes()
        self.receipt.write_bytes(valid.rstrip() + b' ' * (MAX_RECEIPT_BYTES + 1))
        self.assemble()
        self.assert_fresh_receipt()

    def test_mutation_no_regular_file_fifo_receipt(self):
        matching = self.receipt.read_bytes()
        self.receipt.unlink()
        os.mkfifo(self.receipt)
        fd = os.open(self.receipt, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(fd, matching)
            result = self.run_cli(timeout=3)
        finally:
            os.close(fd)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assert_fresh_receipt()

    def test_mutation_no_nonblocking_open_fifo_without_writer(self):
        self.receipt.unlink()
        os.mkfifo(self.receipt)
        result = self.run_cli(timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assert_fresh_receipt()

    def test_mutation_no_nofollow_symlink_receipt(self):
        external = self.root / 'external.json'
        matching = self.receipt.read_bytes()
        external.write_bytes(matching)
        self.receipt.unlink()
        self.receipt.symlink_to(external)
        self.assemble()
        self.assertEqual(external.read_bytes(), matching)
        self.assert_fresh_receipt()

    def test_mutation_invalid_receipt_cannot_skip_assembly(self):
        for invalid in (b'{not json', b'\xff\xfe\x00'):
            with self.subTest(invalid=invalid):
                self.receipt.write_bytes(invalid)
                self.assemble()
                self.assert_fresh_receipt()

    def test_valid_non_object_receipts_fall_through_to_fresh_assembly(self):
        for invalid_shape in (b'[]', b'1'):
            with self.subTest(invalid_shape=invalid_shape):
                self.receipt.write_bytes(invalid_shape)
                self.assemble()
                self.assert_fresh_receipt()

if __name__ == '__main__':
    unittest.main()
