"""Bounded reads for pending squash receipts."""
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import pending_squash


class PendingSquashRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.path = self.state / 'pending-squash-7.json'
        self.args = (self.state, 7, 'a' * 40, 'b' * 40, 'lease', 'branch', 'grant')
        self.row = dict(
            pr=7,
            old_head='a' * 40,
            result='b' * 40,
            generation='lease',
            branch='branch',
            grant='grant',
            phase='pending',
            bundle=None,
        )

    @staticmethod
    def padded(raw, size):
        return raw + b' ' * (size - len(raw))

    def test_exact_cap_is_accepted(self):
        self.path.write_bytes(self.padded(json.dumps(self.row).encode(), 65536))
        self.assertEqual(len(self.path.read_bytes()), 65536)
        self.assertEqual(pending_squash.prepare(*self.args), self.row)

    def test_cap_plus_one_refuses(self):
        self.path.write_bytes(self.padded(json.dumps(self.row).encode(), 65537))
        with self.assertRaises(ValueError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(
            str(caught.exception),
            'regular bounded repair record required: pending-squash-7.json',
        )

    def test_growth_race_refuses(self):
        self.path.write_text(json.dumps(self.row))
        message = 'repair record exceeds byte limit'
        with patch.object(pending_squash, 'read', side_effect=ValueError(message)):
            with self.assertRaises(ValueError) as caught:
                pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), message)

    def test_metadata_race_refuses(self):
        self.path.write_text(json.dumps(self.row))
        message = 'repair record changed during read'
        with patch.object(pending_squash, 'read', side_effect=ValueError(message)):
            with self.assertRaises(ValueError) as caught:
                pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), message)

    def test_dangling_symlink_preserves_create_new(self):
        self.path.symlink_to(self.state / 'missing')
        result = pending_squash.prepare(*self.args)
        self.assertEqual(result, self.row)
        self.assertFalse(self.path.is_symlink())
        self.assertTrue(self.path.exists())

    def test_symlink_refuses(self):
        target = self.state / 'target'
        target.write_text(json.dumps(self.row))
        self.path.symlink_to(target)
        with self.assertRaises(OSError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(caught.exception.errno, errno.ELOOP)

    def test_directory_refuses(self):
        self.path.mkdir()
        with self.assertRaises(ValueError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(
            str(caught.exception),
            'regular bounded repair record required: pending-squash-7.json',
        )

    def test_fifo_refuses_without_blocking(self):
        os.mkfifo(self.path)
        outcome = []
        worker = threading.Thread(target=self._capture, args=(outcome,), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(
            outcome,
            ['regular bounded repair record required: pending-squash-7.json'],
        )

    def _capture(self, outcome):
        try:
            pending_squash.prepare(*self.args)
        except Exception as error:
            outcome.append(str(error))

    def test_invalid_utf8_refuses(self):
        raw = json.dumps({'value': 'PLACEHOLDER'}).encode()
        self.path.write_bytes(raw.replace(b'PLACEHOLDER', b'\xff'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 11: invalid start byte",
        )

    def test_valid_utf8_twin_is_accepted(self):
        row = dict(self.row, label='café')
        self.path.write_text(json.dumps(row, ensure_ascii=False))
        self.assertEqual(pending_squash.prepare(*self.args), row)

    def test_utf16_refuses(self):
        self.path.write_bytes(json.dumps(self.row).encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
        )

    def test_empty_receipt_refuses_as_invalid_json(self):
        self.path.write_bytes(b'')
        with self.assertRaises(json.JSONDecodeError):
            pending_squash.prepare(*self.args)

    def test_bom_prefixed_receipt_refuses(self):
        self.path.write_bytes(b'\xef\xbb\xbf' + json.dumps(self.row).encode())
        with self.assertRaises(json.JSONDecodeError) as caught:
            pending_squash.prepare(*self.args)
        self.assertIn('BOM', str(caught.exception))

    def test_array_root_refuses(self):
        self.path.write_bytes(b'[1]')
        with self.assertRaises(AttributeError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), "'list' object has no attribute 'get'")

    def test_null_root_refuses(self):
        self.path.write_bytes(b'null')
        with self.assertRaises(AttributeError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), "'NoneType' object has no attribute 'get'")

    def test_absent_record_behavior_is_preserved(self):
        self.assertEqual(pending_squash.prepare(*self.args), self.row)
        self.assertEqual(json.loads(self.path.read_text()), self.row)

    def test_retained_receipt_returns_all_original_fields(self):
        retained = dict(self.row, retained_note='preserved')
        self.path.write_text(json.dumps(retained))
        self.assertEqual(pending_squash.prepare(*self.args), retained)

    def test_missing_during_read_raises_file_not_found(self):
        self.path.write_text(json.dumps(self.row))
        with patch.object(pending_squash, 'read', return_value=None):
            with self.assertRaises(FileNotFoundError) as caught:
                pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), str(self.path))

    def test_old_head_mismatch_refuses(self):
        changed = dict(self.row, old_head='c' * 40)
        self.assert_pending_identity_refused(changed)

    def test_result_mismatch_refuses(self):
        changed = dict(self.row, result='c' * 40)
        self.assert_pending_identity_refused(changed)

    def test_branch_mismatch_refuses(self):
        changed = dict(self.row, branch='other')
        self.assert_pending_identity_refused(changed)

    def test_grant_mismatch_refuses(self):
        changed = dict(self.row, grant='other')
        self.assert_pending_identity_refused(changed)

    def assert_pending_identity_refused(self, changed):
        self.path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), 'different pending squash result')

    def test_published_receipt_refuses(self):
        published = dict(self.row, phase='published')
        self.path.write_text(json.dumps(published))
        with self.assertRaises(ValueError) as caught:
            pending_squash.prepare(*self.args)
        self.assertEqual(str(caught.exception), 'squash authority already completed')
