"""Canonical repair metadata repeats authoritative bytes without changing admission."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class BodyAssembly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.body = self.root/'body.md'
        self.admission = self.root/'frozen.md'
        self.receipt = self.root/'receipt.json'
        self.fallback = self.root/'current.md'
        self.fallback.write_text('Legacy LIBRARY_ADMISSION\nNONE: existing helpers only\n')

    def assemble(self):
        return subprocess.run(['python3', '-B', str(ROOT/'sup/author_selfcheck.py'), '--assemble',
                               str(self.body), str(self.admission), str(self.receipt), str(self.fallback)],
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'), capture_output=True, text=True)

    def test_exact_frozen_bytes_and_proposed_narrative_bind_idempotent_receipt(self):
        frozen = b'# Frozen APIs\r\nLIBRARY_ADMISSION: seven | pathlib | exact bytes\r\nNONE: no replacement\n'
        proposed = b'Complete repair narrative; verification honestly failed.\n'
        self.admission.write_bytes(frozen)
        self.body.write_bytes(proposed)
        result = self.assemble()
        self.assertEqual(result.returncode, 0, result.stderr)
        assembled = self.body.read_bytes()
        receipt = self.receipt.read_bytes()
        row = json.loads(receipt)
        self.assertTrue(assembled.startswith(proposed))
        self.assertIn(frozen, assembled)
        self.assertEqual(self.admission.read_bytes(), frozen)
        self.assertEqual(row['proposed_body_sha256'], hashlib.sha256(proposed).hexdigest())
        self.assertEqual(row['body_sha256'], hashlib.sha256(assembled).hexdigest())
        self.assertEqual(row['admission_sha256'], hashlib.sha256(frozen).hexdigest())
        self.assertEqual(self.assemble().returncode, 0)
        self.assertEqual(self.body.read_bytes(), assembled)
        self.assertEqual(self.receipt.read_bytes(), receipt)
        # A replacement narrative must never inherit the previous body digest.
        self.body.write_text('Changed narrative\n')
        self.assertEqual(self.assemble().returncode, 0)
        self.assertNotEqual(json.loads(self.receipt.read_text())['body_sha256'], row['body_sha256'])

    def test_frozen_record_wins_over_old_body_and_missing_record_refuses(self):
        self.body.write_text('Narrative\n')
        self.admission.write_text('No admission entries\n')
        self.fallback.write_text('No authoritative entries\n')
        self.assertNotEqual(self.assemble().returncode, 0)
        self.assertEqual(self.body.read_text(), 'Narrative\n')
        self.assertFalse(self.receipt.exists())
        self.admission.unlink()
        self.fallback.write_text('Legacy narrative LIBRARY_ADMISSION\nNONE: existing helpers only\n')
        self.assertEqual(self.assemble().returncode, 0)
        self.assertIn(b'NONE: existing helpers only', self.body.read_bytes())
        self.assertNotIn(b'Legacy narrative', self.body.read_bytes())

    def test_empty_or_entryless_archive_uses_same_legacy_entries_as_checker(self):
        for raw in (b'', b'Archive without entries\n'):
            with self.subTest(raw=raw):
                self.admission.write_bytes(raw)
                self.body.write_text('Replacement narrative\n')
                self.assertEqual(self.assemble().returncode, 0)
                assembled = self.body.read_text()
                self.assertIn('NONE: existing helpers only', assembled)
                self.assertNotIn('Legacy', assembled)
                self.assertEqual(self.admission.read_bytes(), raw)
                before = self.body.read_bytes()
                self.assertEqual(self.assemble().returncode, 0)
                self.assertEqual(self.body.read_bytes(), before)

    def test_current_legacy_body_is_not_appended_again(self):
        self.body.write_bytes(self.fallback.read_bytes())
        before = self.body.read_bytes()
        self.assertEqual(self.assemble().returncode, 0)
        self.assertEqual(self.body.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
