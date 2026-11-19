import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.plan_legacy_receipt import sha256_file, verify_receipt
from sup.tests.test_plan_enforcement import PN


class LegacyReceiptCommitIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pilot_file = self.root / 'pilot.py'
        self.pilot_file.write_text('fixture\n', encoding='utf-8')

    def receipt(self, commit_rows=(), include_commit=True):
        lines = ['STATUS: FINAL']
        if include_commit:
            lines.extend(commit_rows)
        lines.append(f'PILOT_FILE_SHA256: {sha256_file(self.pilot_file)} {self.pilot_file}')
        lines.extend(f'CASE_{case}: PASS evidence/case-{case}.log' for case in 'ABCDEFGH')
        lines.append('INDEPENDENT_REVIEWER: Reviewer session')
        path = self.root / 'receipt.txt'
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return path

    def verify(self, path):
        return verify_receipt(path, [self.pilot_file], 'ABCDEFGH')

    def test_commit_identity_rejects_noncanonical_value(self):
        for value in ('A' * 40, 'a' * 6, '', 'g' * 40):
            with self.subTest(value=value):
                self.assertTrue(self.verify(self.receipt([f'PILOT_COMMIT: {value}'])))
        for value in ('a' * 7, 'a' * 40):
            with self.subTest(value=value):
                self.assertEqual(self.verify(self.receipt([f'PILOT_COMMIT: {value}'])), [])

    def test_commit_identity_rejects_trailing_junk_after_hex(self):
        value = 'a' * 40 + 'junk'
        self.assertTrue(self.verify(self.receipt([f'PILOT_COMMIT: {value}'])))

    def test_commit_identity_rejects_41_hex_characters(self):
        value = 'a' * 41
        self.assertTrue(self.verify(self.receipt([f'PILOT_COMMIT: {value}'])))

    def test_commit_identity_rejects_missing_space_after_prefix(self):
        self.assertTrue(self.verify(self.receipt(['PILOT_COMMIT:' + 'a' * 40])))

    def test_duplicate_or_malformed_commit_row_refuses(self):
        fixtures = (
            ['PILOT_COMMIT: ' + 'a' * 40, 'PILOT_COMMIT: ' + 'b' * 40],
            ['PILOT_COMMIT: ' + 'a' * 40, 'PILOT_COMMIT: malformed'],
        )
        for rows in fixtures:
            with self.subTest(rows=rows):
                self.assertTrue(self.verify(self.receipt(rows)))

    def test_missing_commit_row_refuses(self):
        self.assertTrue(self.verify(self.receipt(include_commit=False)))

    def test_public_dispatcher_accepts_legacy_receipt_with_one_file(self):
        path = self.receipt(['PILOT_COMMIT: ' + 'a' * 40])
        self.assertEqual(PN.verify_receipt(path, [self.pilot_file]), [])


if __name__ == '__main__':
    unittest.main()
