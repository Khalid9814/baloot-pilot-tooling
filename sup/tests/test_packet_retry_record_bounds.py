import json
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
        with self.assertRaisesRegex(ValueError, '^regular bounded repair record required: ' + self.receipt.name + '$'):
            self.verify()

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
            with self.assertRaisesRegex(ValueError, '^repair record exceeds byte limit$'):
                self.verify()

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
            with self.assertRaisesRegex(ValueError, '^repair record changed during read$'):
                self.verify()

    def test_symlink_refuses(self):
        target = self.root / 'target'
        target.write_bytes(json.dumps(self.row).encode())
        self.receipt.unlink()
        self.receipt.symlink_to(target)
        with self.assertRaises(OSError) as caught:
            self.verify()
        self.assertEqual(caught.exception.errno, 40)

    def test_dangling_symlink_refuses(self):
        self.receipt.unlink()
        self.receipt.symlink_to(self.root / 'missing')
        with self.assertRaises(OSError) as caught:
            self.verify()
        self.assertEqual(caught.exception.errno, 40)

    def test_directory_refuses(self):
        self.receipt.unlink()
        self.receipt.mkdir()
        with self.assertRaisesRegex(ValueError, '^regular bounded repair record required: ' + self.receipt.name + '$'):
            self.verify()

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
        self.receipt.write_bytes(content.replace(b'REQUEUED', b'REQUEUED\xff', 1))
        with self.assertRaises(UnicodeDecodeError):
            self.verify()

    def test_valid_utf8_twin_is_accepted(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode())
        self.assertEqual(self.verify(), {'REQUEUED': '1'})

    def test_utf16_refuses(self):
        self.receipt.write_bytes(json.dumps(self.row, sort_keys=True).encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError):
            self.verify()

    def test_nonobject_roots_refuse(self):
        for content in (b'[1]', b'null'):
            with self.subTest(content=content):
                self.receipt.write_bytes(content)
                with self.assertRaises((AttributeError, ValueError)):
                    self.verify()

    def test_absent_record_behavior_is_preserved(self):
        self.receipt.unlink()
        with self.assertRaises(FileNotFoundError) as caught:
            self.verify()
        self.assertEqual(caught.exception.errno, 2)

    def test_caller_policy_validation_remains(self):
        self.row['metadata'] = {'REQUEUED': '3'}
        with self.assertRaisesRegex(ValueError, '^retry limit$'):
            self.verify()
        self.row['metadata'] = {'REQUEUED': '1'}
        self.row['receipt'] = '0' * 64
        with self.assertRaisesRegex(ValueError, '^retry receipt identity mismatch$'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
