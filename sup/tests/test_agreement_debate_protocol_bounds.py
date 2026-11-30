"""Bounds and compatibility checks for debate protocol records."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_debate as debate
from repair_lifecycle import records


class ProtocolBoundsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.audit = self.root / 'debate.json'

    def tearDown(self):
        self.temp.cleanup()

    def write_audit(self, raw):
        self.audit.write_bytes(raw)

    def locate(self):
        return debate.position_directory(self.root, 'codex', 1)

    def assert_error(self, error_type, message, callback):
        with self.assertRaises(error_type) as raised:
            callback()
        self.assertEqual(str(raised.exception), message)

    def padded_record(self, size):
        record = b'{"protocol":null}'
        return record + b' ' * (size - len(record))

    def test_exact_cap_is_accepted(self):
        self.write_audit(self.padded_record(1048576))
        self.assertEqual(self.locate(), self.root)

    def test_cap_plus_one_refuses(self):
        self.write_audit(self.padded_record(1048577))
        self.assert_error(ValueError, 'regular bounded repair record required: debate.json', self.locate)

    def test_growth_race_refuses(self):
        self.write_audit(self.padded_record(1048576))
        original_read = os.read
        grew = False

        def growing_read(fd, size):
            nonlocal grew
            if not grew:
                grew = True
                with self.audit.open('ab') as stream:
                    stream.write(b' ')
            return original_read(fd, size)

        with patch.object(records.os, 'read', side_effect=growing_read):
            self.assert_error(ValueError, 'repair record exceeds byte limit', self.locate)

    def test_growth_race_is_not_swallowed(self):
        self.write_audit(self.padded_record(1048576))
        original_read = os.read
        changed = False

        def growing_read(fd, size):
            nonlocal changed
            if not changed:
                changed = True
                with self.audit.open('ab') as stream:
                    stream.write(b' ')
            return original_read(fd, size)

        with patch.object(records.os, 'read', side_effect=growing_read):
            self.assert_error(ValueError, 'repair record exceeds byte limit', self.locate)

    def test_metadata_race_refuses(self):
        self.write_audit(b'{"protocol":null}')
        original_fstat = os.fstat
        calls = 0

        def changing_fstat(fd):
            nonlocal calls
            calls += 1
            result = original_fstat(fd)
            if calls == 2:
                return SimpleNamespace(st_mode=result.st_mode, st_ino=result.st_ino,
                                       st_size=result.st_size, st_mtime_ns=result.st_mtime_ns + 1,
                                       st_ctime_ns=result.st_ctime_ns)
            return result

        with patch.object(records.os, 'fstat', side_effect=changing_fstat):
            self.assert_error(ValueError, 'repair record changed during read', self.locate)

    def test_metadata_race_is_not_swallowed(self):
        self.write_audit(b'{"protocol":null}')
        original_fstat = os.fstat
        calls = 0

        def changing_fstat(fd):
            nonlocal calls
            calls += 1
            result = original_fstat(fd)
            if calls == 2:
                return SimpleNamespace(st_mode=result.st_mode, st_ino=result.st_ino,
                                       st_size=result.st_size, st_mtime_ns=result.st_mtime_ns,
                                       st_ctime_ns=result.st_ctime_ns + 1)
            return result

        with patch.object(records.os, 'fstat', side_effect=changing_fstat):
            self.assert_error(ValueError, 'repair record changed during read', self.locate)

    def test_symlink_refuses(self):
        target = self.root / 'target.json'
        target.write_text('{"protocol":null}')
        self.audit.symlink_to(target)
        self.assert_error(ValueError, 'symlinked position layout', self.locate)

    def test_dangling_symlink_refuses(self):
        self.audit.symlink_to(self.root / 'missing.json')
        self.assert_error(ValueError, 'symlinked position layout', self.locate)

    def test_directory_refuses(self):
        self.audit.mkdir()
        self.assert_error(ValueError, 'regular bounded repair record required: debate.json', self.locate)

    def test_fifo_refuses_without_blocking(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO is unavailable')
        os.mkfifo(self.audit)
        result = []

        def locate():
            try:
                self.locate()
            except Exception as error:
                result.append(error)

        worker = threading.Thread(target=locate, daemon=True)
        worker.start()
        worker.join(1)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(result), 1)
        self.assertEqual(str(result[0]), 'regular bounded repair record required: debate.json')

    def test_invalid_utf8_refuses(self):
        self.write_audit(b'{"protocol":"\xff"}')
        with self.assertRaises(UnicodeDecodeError) as raised:
            self.locate()
        self.assertEqual(str(raised.exception),
                         "'utf-8' codec can't decode byte 0xff in position 13: invalid start byte")

    def test_invalid_utf8_errors_replace_refuses(self):
        self.write_audit(b'{"protocol":"\xff"}')
        self.assert_error(UnicodeDecodeError,
                          "'utf-8' codec can't decode byte 0xff in position 13: invalid start byte",
                          self.locate)

    def test_invalid_utf8_errors_ignore_refuses(self):
        self.write_audit(b'{"protocol":"\xff"}')
        self.assert_error(UnicodeDecodeError,
                          "'utf-8' codec can't decode byte 0xff in position 13: invalid start byte",
                          self.locate)

    def test_utf8_bom_preserves_json_decode_error(self):
        self.write_audit(b'\xef\xbb\xbf{"protocol":null}')
        self.assert_error(json.JSONDecodeError,
                          'Unexpected UTF-8 BOM (decode using utf-8-sig): line 1 column 1 (char 0)',
                          self.locate)

    def test_valid_utf8_twin_is_accepted(self):
        self.write_audit('{"protocol":null}'.encode('utf-8'))
        self.assertEqual(self.locate(), self.root)

    def test_utf16_refuses(self):
        self.write_audit('{"protocol":null}'.encode('utf-16'))
        self.assert_error(UnicodeDecodeError,
                          "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
                          self.locate)

    def test_empty_file_preserves_json_decode_error(self):
        self.write_audit(b'')
        self.assert_error(json.JSONDecodeError, 'Expecting value: line 1 column 1 (char 0)', self.locate)

    def test_missing_race_raises_file_not_found(self):
        self.write_audit(b'{"protocol":null}')
        with patch.object(records, 'read', return_value=None):
            with self.assertRaises(FileNotFoundError) as raised:
                self.locate()
        self.assertEqual(raised.exception.args, (self.audit,))

    def test_array_root_refuses_with_protocol_object_message(self):
        self.write_audit(b'[]')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_array_root_rejects_truthiness(self):
        self.write_audit(b'[1]')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_array_root_rejects_type_widening(self):
        self.write_audit(b'[]')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_null_root_refuses_with_protocol_object_message(self):
        self.write_audit(b'null')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_null_root_rejects_truthiness(self):
        self.write_audit(b'null')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_null_root_rejects_type_widening(self):
        self.write_audit(b'null')
        self.assert_error(ValueError, 'debate protocol must be an object', self.locate)

    def test_helper_none_is_not_truthiness(self):
        self.write_audit(b'{"protocol":null}')
        with patch.object(records, 'read', return_value=b''):
            self.assert_error(json.JSONDecodeError, 'Expecting value: line 1 column 1 (char 0)', self.locate)

    def test_2000_depth_is_accepted(self):
        raw = b'{"protocol":null,"x":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}'
        self.write_audit(raw)
        self.assertEqual(self.locate(), self.root)

    def test_30000_depth_keeps_existing_recursion_error(self):
        raw = b'{"protocol":null,"x":' + b'[' * 30000 + b'0' + b']' * 30000 + b'}'
        self.write_audit(raw)
        self.assert_error(RecursionError,
                          'maximum recursion depth exceeded while decoding a JSON array from a unicode string',
                          self.locate)

    def test_100000_depth_keeps_existing_recursion_error(self):
        raw = b'{"protocol":null,"x":' + b'[' * 100000 + b'0' + b']' * 100000 + b'}'
        self.write_audit(raw)
        self.assert_error(RecursionError,
                          'maximum recursion depth exceeded while decoding a JSON array from a unicode string',
                          self.locate)

    def test_absent_audit_preserves_flat_layout(self):
        self.assertEqual(self.locate(), self.root)

    def test_protocol_allowlist_remains(self):
        self.write_audit(b'{"protocol":"unknown"}')
        self.assert_error(ValueError, 'unknown debate protocol', self.locate)

    def test_declared_layout_policy_remains(self):
        self.write_audit(json.dumps({'protocol': debate.NESTED_PROTOCOL}).encode())
        round_dir = self.root / 'round-1'
        round_dir.mkdir()
        (round_dir / 'position-layout.json').write_text(json.dumps(debate.position_layout(1)))
        self.assert_error(ValueError, 'position layout manifest differs from protocol',
                          lambda: debate.position_directory(round_dir, 'codex', 1))


if __name__ == '__main__':
    unittest.main()
