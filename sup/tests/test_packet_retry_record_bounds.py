import json
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from packet_retry import issue, verify
from repair_lifecycle import records


class PacketRetryRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.raw = b'TASK_CODE: RETRY\nEXPECTED_FILES: task.py\n'
        self.row = issue(self.state, self.raw, {'REQUEUED': '1'})
        self.receipt = self.state / 'packet-retries' / (self.row['receipt'] + '.json')

    def verify(self):
        return verify(self.state, self.raw, self.row)

    def test_exact_cap_is_accepted(self):
        content = json.dumps(self.row, sort_keys=True).encode()
        self.assertLessEqual(len(content), 65536)
        self.receipt.write_bytes(content + b' ' * (65536 - len(content)))
        self.assertEqual(self.verify(), {'REQUEUED': '1'})

    def test_cap_plus_one_refuses(self):
        content = json.dumps(self.row, sort_keys=True).encode()
        self.receipt.write_bytes(content + b' ' * (65537 - len(content)))
        with self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(
            str(caught.exception),
            'regular bounded repair record required: ' + self.receipt.name,
        )

    def test_growth_race_refuses(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode())
        original = records.os.read
        grown = False

        def grow(fd, size):
            nonlocal grown
            result = original(fd, size)
            if not grown:
                grown = True
                with self.receipt.open('ab') as stream:
                    stream.write(b' ' * 65537)
            return result

        with patch.object(records.os, 'read', side_effect=grow):
            with self.assertRaises(ValueError) as caught:
                self.verify()
        self.assertEqual(str(caught.exception), 'repair record exceeds byte limit')

    def test_metadata_race_refuses(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode())
        original = records.os.read
        changed = False

        def modify(fd, size):
            nonlocal changed
            result = original(fd, size)
            if not changed:
                changed = True
                with self.receipt.open('ab') as stream:
                    stream.write(b' ')
            return result

        with patch.object(records.os, 'read', side_effect=modify):
            with self.assertRaises(ValueError) as caught:
                self.verify()
        self.assertEqual(str(caught.exception), 'repair record changed during read')

    def test_symlink_refuses(self):
        target = self.root / 'target'
        target.write_bytes(json.dumps(self.row).encode())
        self.receipt.unlink()
        self.receipt.symlink_to(target)
        with self.assertRaises(OSError) as caught:
            self.verify()
        self.assertEqual(caught.exception.errno, 40)
        self.assertEqual(caught.exception.strerror, 'Too many levels of symbolic links')
        self.assertEqual(
            str(caught.exception),
            "[Errno 40] Too many levels of symbolic links: '" + str(self.receipt) + "'",
        )

    def test_dangling_symlink_refuses(self):
        self.receipt.unlink()
        self.receipt.symlink_to(self.root / 'missing')
        with self.assertRaises(OSError) as caught:
            self.verify()
        self.assertEqual(caught.exception.errno, 40)
        self.assertEqual(caught.exception.strerror, 'Too many levels of symbolic links')
        self.assertEqual(
            str(caught.exception),
            "[Errno 40] Too many levels of symbolic links: '" + str(self.receipt) + "'",
        )

    def test_directory_refuses(self):
        self.receipt.unlink()
        self.receipt.mkdir()
        with self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(
            str(caught.exception),
            'regular bounded repair record required: ' + self.receipt.name,
        )

    def test_fifo_refuses_without_blocking(self):
        self.receipt.unlink()
        os.mkfifo(self.receipt)
        results = []
        worker = threading.Thread(target=lambda: self._capture(results), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], ValueError)
        self.assertEqual(str(results[0]), 'regular bounded repair record required: ' + self.receipt.name)

    def _capture(self, results):
        try:
            self.verify()
        except Exception as error:
            results.append(error)

    def test_invalid_utf8_refuses(self):
        content = json.dumps(self.row, sort_keys=True).encode()
        malformed = content.replace(b'"REQUEUED": "1"', b'"REQUEUED": "1\xff"', 1)
        self.receipt.write_bytes(malformed)
        with self.assertRaises(UnicodeDecodeError) as caught:
            self.verify()
        message = "'utf-8' codec can't decode byte 0xff in position "
        message += str(malformed.index(b'\xff')) + ': invalid start byte'
        self.assertEqual(str(caught.exception), message)

    def test_valid_utf8_twin_is_accepted(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode())
        self.assertEqual(self.verify(), {'REQUEUED': '1'})

    def test_metadata_without_retained_patch_is_accepted(self):
        self.assertEqual(self.verify(), {'REQUEUED': '1'})

    def test_utf16_refuses(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            self.verify()
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
        )

    def test_empty_receipt_refuses_as_invalid_json(self):
        self.receipt.write_bytes(b'')
        with self.assertRaises(json.JSONDecodeError):
            self.verify()

    def test_bom_prefixed_receipt_refuses(self):
        content = json.dumps(self.row, sort_keys=True).encode()
        self.receipt.write_bytes(b'\xef\xbb\xbf' + content)
        with self.assertRaises(json.JSONDecodeError) as caught:
            self.verify()
        self.assertIn('BOM', str(caught.exception))

    def test_nonobject_roots_refuse(self):
        for content in (b'[1]', b'null'):
            with self.subTest(content=content):
                self.receipt.write_bytes(content)
                with self.assertRaises(ValueError) as caught:
                    self.verify()
                self.assertEqual(
                    str(caught.exception),
                    'retry envelope differs from central issuance',
                )

    def test_absent_record_behavior_is_preserved(self):
        self.receipt.unlink()
        with self.assertRaises(FileNotFoundError) as caught:
            self.verify()
        self.assertEqual(
            (caught.exception.errno, caught.exception.strerror, caught.exception.filename),
            (2, 'No such file or directory', str(self.receipt)),
        )

    def test_caller_policy_validation_remains(self):
        self.row['metadata'] = {'REQUEUED': '3'}
        with self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(str(caught.exception), 'retry limit')
        self.row['metadata'] = {'REQUEUED': '1'}
        self.row['receipt'] = '0' * 64
        self.receipt.write_text(json.dumps(self.row, sort_keys=True))
        with self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(str(caught.exception), 'retry receipt identity mismatch')

    def test_row_type_refuses(self):
        with self.assertRaises(ValueError) as caught:
            verify(self.state, self.raw, None)
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_row_shape_refuses(self):
        row = dict(self.row, unexpected=True)
        self.receipt.write_text(json.dumps(row, sort_keys=True))
        with self.assertRaises(ValueError) as caught:
            verify(self.state, self.raw, row)
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_version_type_refuses(self):
        row = dict(self.row, version=True)
        with self.assertRaises(ValueError) as caught:
            verify(self.state, self.raw, row)
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_version_value_refuses(self):
        row = dict(self.row, version=2)
        self.receipt.write_text(json.dumps(row, sort_keys=True))
        with self.assertRaises(ValueError) as caught:
            verify(self.state, self.raw, row)
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_packet_hash_refuses(self):
        row = dict(self.row, packet_sha256='0' * 64)
        self.receipt.write_text(json.dumps(row, sort_keys=True))
        with self.assertRaises(ValueError) as caught:
            verify(self.state, self.raw, row)
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_retained_row_identity_refuses(self):
        self.receipt.write_text(json.dumps(dict(self.row, metadata={'REQUEUED': '2'})))
        with self.assertRaises(ValueError) as caught:
            self.verify()
        self.assertEqual(str(caught.exception), 'retry envelope differs from central issuance')

    def test_retained_patch_hash_refuses(self):
        patch_path = self.state / 'wip-old.patch'
        patch_path.write_bytes(b'original patch')
        metadata = {
            'PREVIOUS-ATTEMPT-PATCH': str(patch_path),
            'PREVIOUS_PATCH_SHA256': hashlib.sha256(b'original patch').hexdigest(),
        }
        row = issue(self.state, self.raw, metadata)
        original_read_bytes = Path.read_bytes
        reads = 0

        def change_after_validation(path):
            nonlocal reads
            reads += 1
            if path == patch_path and reads == 2:
                return b'changed patch'
            return original_read_bytes(path)

        with patch.object(Path, 'read_bytes', autospec=True, side_effect=change_after_validation):
            with self.assertRaises(ValueError) as caught:
                verify(self.state, self.raw, row)
        self.assertEqual(str(caught.exception), 'retained retry patch changed')


if __name__ == '__main__':
    unittest.main()
