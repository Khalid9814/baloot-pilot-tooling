import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from isolation_audit import RECEIPT_BYTES, _read_path, access_events, seal
from launch_accounting import launch_failed, session_ran


class LaunchReceiptBoundsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.log = self.directory / 'run.log'
        self.receipt_path = self.directory / 'receipt.json'
        self.run_id = 'receipt-bound-run'
        self.mode = 'prove'
        self.code = 7
        self.config = dict(profile='position', position_agent='Codex', cwd='/fixture',
            run_id=self.run_id, position=dict(base='a' * 40, inputs_sha256='b' * 64),
            sources={'isolation_audit.py': '0' * 64}, skeleton_dirs=[], login=[], mounts=[])
        access_events(self.directory, self.config, self.mode)
        self.receipt = seal(self.directory, self.config, self.run_id, self.mode,
            self.code, True)
        self._write_log()

    def _write_log(self):
        self.log.write_text('ISOLATION mode=' + self.mode + ' run=' + self.run_id +
            ' evidence=' + str(self.directory) + '\n')

    def _both(self):
        return (session_ran(self.log, 0, self.code), launch_failed(self.log, 0, self.code))

    def _oversize(self):
        padding = ' ' * (RECEIPT_BYTES + 1 - len(json.dumps(self.receipt).encode('utf-8')))
        self.receipt_path.write_text(json.dumps(self.receipt) + padding)

    def test_session_ran_rejects_oversized_receipt(self):
        self._oversize()
        with self.assertRaises(ValueError) as caught:
            _read_path(self.receipt_path)
        self.assertEqual(str(caught.exception), 'isolation artifact exceeds byte limit')
        self.assertFalse(session_ran(self.log, 0, self.code))

    def test_launch_failed_rejects_oversized_receipt(self):
        self._oversize()
        with self.assertRaises(ValueError) as caught:
            _read_path(self.receipt_path)
        self.assertEqual(str(caught.exception), 'isolation artifact exceeds byte limit')
        self.assertTrue(launch_failed(self.log, 0, self.code))

    def test_exact_cap_receipt_is_accepted_by_both_readers(self):
        content = json.dumps(self.receipt)
        padding = ' ' * (RECEIPT_BYTES - len(content.encode('utf-8')))
        self.receipt_path.write_text(content + padding)
        self.assertEqual(len(_read_path(self.receipt_path)), RECEIPT_BYTES)
        self.assertEqual(self._both(), (True, False))

    def test_directory_receipt_is_refused_by_both_readers(self):
        self.receipt_path.unlink()
        self.receipt_path.mkdir()
        with self.assertRaises(ValueError) as caught:
            _read_path(self.receipt_path)
        self.assertEqual(str(caught.exception), 'isolation artifact is not a regular file')
        self.assertEqual(self._both(), (False, True))

    def test_symlinked_receipt_is_refused_by_both_readers(self):
        copy = self.directory / 'valid-copy.json'
        copy.write_text(json.dumps(self.receipt))
        self.receipt_path.unlink()
        self.receipt_path.symlink_to(copy)
        self.assertEqual(self._both(), (False, True))
        with self.assertRaises(OSError) as caught:
            _read_path(self.receipt_path)
        self.assertEqual(str(caught.exception),
            "[Errno 40] Too many levels of symbolic links: 'receipt.json'")

    def test_utf16_receipt_is_not_accepted(self):
        self.receipt_path.write_bytes(json.dumps(self.receipt).encode('utf-16'))
        self.assertEqual(self._both(), (False, True))

    def test_invalid_utf8_inside_a_string_is_not_accepted(self):
        receipt = dict(self.receipt, note='MARKER')
        raw = json.dumps(receipt).encode('utf-8').replace(b'MARKER', b'\xff')
        self.receipt_path.write_bytes(raw)
        self.assertEqual(self._both(), (False, True))

    def test_the_same_receipt_with_valid_utf8_is_accepted(self):
        receipt = dict(self.receipt, note='MARKER')
        self.receipt_path.write_bytes(json.dumps(receipt).encode('utf-8'))
        self.assertEqual(self._both(), (True, False))


if __name__ == '__main__':
    unittest.main()
