"""Bounded fallback reads for clarification state."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_inputs as ai
import repair_lifecycle.records as records
from owner_continuation import CONTINUATION_OUTBOX_MAX_BYTES


class ClarificationStateBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'owner-telegram-state.json'
        self.owner = SimpleNamespace(state=self.root)

    def write(self, raw):
        self.path.write_bytes(raw)

    def state(self):
        return ai._clarification_state(self.owner)

    def valid(self, questions=None):
        return json.dumps({'questions': questions or {}}).encode()

    def cap_state(self):
        prefix = b'{"questions":{},"padding":"'
        raw = prefix + b'x' * (4194304 - len(prefix) - 2) + b'"}'
        self.write(raw)

    def test_exact_cap_is_accepted(self):
        self.assertEqual(CONTINUATION_OUTBOX_MAX_BYTES, 4194304)
        self.cap_state()
        self.assertEqual(self.path.stat().st_size, 4194304)
        self.assertEqual(self.state(), {})

    def test_cap_plus_one_returns_none(self):
        self.assertEqual(CONTINUATION_OUTBOX_MAX_BYTES, 4194304)
        prefix = b'{"questions":{},"padding":"'
        raw = prefix + b'x' * (4194305 - len(prefix) - 2) + b'"}'
        self.assertEqual(len(raw), 4194305)
        self.write(raw)
        self.assertIsNone(self.state())

    def test_growth_race_helper_message(self):
        self.cap_state()
        real_read = os.read
        grew = False

        def grow(fd, size):
            nonlocal grew
            chunk = real_read(fd, size)
            if chunk and not grew:
                grew = True
                with self.path.open('ab') as stream:
                    stream.write(b' ')
            return chunk

        with patch.object(records.os, 'read', side_effect=grow):
            with self.assertRaises(ValueError) as raised:
                records.read(self.path, 4194304)
            self.assertEqual(str(raised.exception), 'repair record exceeds byte limit')

    def test_growth_race_maps_to_none(self):
        self.cap_state()
        real_read = os.read
        grew = False

        def grow(fd, size):
            nonlocal grew
            chunk = real_read(fd, size)
            if chunk and not grew:
                grew = True
                with self.path.open('ab') as stream:
                    stream.write(b' ')
            return chunk

        with patch.object(records.os, 'read', side_effect=grow):
            self.assertIsNone(self.state())

    def test_metadata_race_helper_message(self):
        self.write(self.valid())
        real_fstat = os.fstat
        calls = 0

        def changed(fd):
            nonlocal calls
            calls += 1
            result = real_fstat(fd)
            if calls == 2:
                return SimpleNamespace(st_mode=result.st_mode, st_size=result.st_size + 1,
                                       st_ino=result.st_ino, st_mtime_ns=result.st_mtime_ns,
                                       st_ctime_ns=result.st_ctime_ns)
            return result

        with patch.object(records.os, 'fstat', side_effect=changed):
            with self.assertRaises(ValueError) as raised:
                records.read(self.path, 4096)
            self.assertEqual(str(raised.exception), 'repair record changed during read')

    def test_metadata_race_maps_to_none(self):
        self.write(self.valid())
        real_fstat = os.fstat
        calls = 0

        def changed(fd):
            nonlocal calls
            calls += 1
            result = real_fstat(fd)
            if calls == 2:
                return SimpleNamespace(st_mode=result.st_mode, st_size=result.st_size + 1,
                                       st_ino=result.st_ino, st_mtime_ns=result.st_mtime_ns,
                                       st_ctime_ns=result.st_ctime_ns)
            return result

        with patch.object(records.os, 'fstat', side_effect=changed):
            self.assertIsNone(self.state())

    def test_existing_target_symlink_returns_none(self):
        target = self.root / 'target'
        target.write_bytes(self.valid())
        self.path.symlink_to(target)
        self.assertIsNone(self.state())

    def test_dangling_symlink_returns_none(self):
        self.path.symlink_to(self.root / 'missing')
        self.assertIsNone(self.state())

    def test_directory_helper_message(self):
        self.path.mkdir()
        with self.assertRaises(ValueError) as raised:
            records.read(self.path, 4194304)
        self.assertEqual(
            str(raised.exception),
            'regular bounded repair record required: owner-telegram-state.json')
        self.assertIsNone(self.state())

    def test_fifo_helper_message(self):
        os.mkfifo(self.path)
        with self.assertRaises(ValueError) as raised:
            records.read(self.path, 4194304)
        self.assertEqual(
            str(raised.exception),
            'regular bounded repair record required: owner-telegram-state.json')
        self.assertIsNone(self.state())

    def test_cap_plus_one_helper_message(self):
        prefix = b'{"questions":{},"padding":"'
        raw = prefix + b'x' * (4194305 - len(prefix) - 2) + b'"}'
        self.write(raw)
        with self.assertRaises(ValueError) as raised:
            records.read(self.path, 4194304)
        self.assertEqual(
            str(raised.exception),
            'regular bounded repair record required: owner-telegram-state.json')
        self.assertIsNone(self.state())

    def test_fifo_returns_none_without_blocking(self):
        os.mkfifo(self.path)
        result = []
        thread = threading.Thread(target=lambda: result.append(self.state()), daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result, [None])

    def test_invalid_utf8_returns_none(self):
        raw = json.dumps({'questions': {'x': 'PLACEHOLDER'}}).encode()
        self.write(raw.replace(b'PLACEHOLDER', b'\xff'))
        self.assertIsNone(self.state())

    def test_invalid_utf8_errors_replace_returns_none(self):
        self.test_invalid_utf8_returns_none()

    def test_invalid_utf8_errors_ignore_returns_none(self):
        self.test_invalid_utf8_returns_none()

    def test_encoded_surrogate_returns_none(self):
        self.write(b'{"questions":{"x":"\xed\xa0\x80"}}')
        self.assertIsNone(self.state())

    def test_utf8_bom_state_returns_none(self):
        self.write(b'\xef\xbb\xbf' + self.valid({'x': {'question': 'q'}}))
        self.assertIsNone(self.state())

    def test_valid_utf8_twin_is_accepted(self):
        self.write(self.valid({'x': {'question': 'q'}}))
        self.assertEqual(self.state(), {'x': {'question': 'q'}})

    def test_utf16_state_returns_none(self):
        self.write(json.dumps({'questions': {'x': {'question': 'q'}}}).encode('utf-16'))
        self.assertIsNone(self.state())

    def test_empty_state_returns_none(self):
        self.write(b'')
        self.assertIsNone(self.state())

    def test_array_root_returns_none(self):
        self.write(b'[]')
        self.assertIsNone(self.state())

    def test_array_root_rejects_truthiness(self):
        self.write(b'[1]')
        self.assertIsNone(self.state())

    def test_array_root_rejects_type_widening(self):
        self.write(b'[1]')
        self.assertIsNone(self.state())

    def test_questions_list_returns_none(self):
        self.write(b'{"questions":[]}')
        self.assertIsNone(self.state())

    def test_questions_list_rejects_truthiness(self):
        self.write(b'{"questions":[1]}')
        self.assertIsNone(self.state())

    def test_questions_list_rejects_type_widening(self):
        self.write(b'{"questions":[1]}')
        self.assertIsNone(self.state())

    def test_missing_questions_key_returns_none(self):
        self.write(b'{}')
        self.assertIsNone(self.state())

    def test_2000_depth_is_accepted(self):
        self.write(b'{"questions":{"k":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}}')
        result = self.state()
        self.assertIsInstance(result, dict)
        self.assertIn('k', result)

    def test_30000_depth_returns_none(self):
        self.write(b'{"questions":{"k":' + b'[' * 30000 + b'0' + b']' * 30000 + b'}}')
        self.assertIsNone(self.state())

    def test_100000_depth_returns_none(self):
        self.write(b'{"questions":{"k":' + b'[' * 100000 + b'0' + b']' * 100000 + b'}}')
        self.assertIsNone(self.state())

    def test_absent_state_returns_empty_mapping(self):
        self.assertEqual(self.state(), {})

    def test_non_string_state_returns_empty_mapping(self):
        owner = SimpleNamespace(state=1)
        self.assertEqual(ai._clarification_state(owner), {})

    def test_non_string_state_short_circuits_before_path(self):
        owner = SimpleNamespace(state=1)
        with patch.object(ai, 'Path', side_effect=AssertionError('invalid state reached Path')):
            self.assertEqual(ai._clarification_state(owner), {})

    def test_missing_state_attribute_returns_empty_mapping(self):
        owner = SimpleNamespace()
        self.assertEqual(ai._clarification_state(owner), {})

    def test_null_root_returns_none(self):
        self.write(b'null')
        self.assertIsNone(self.state())

    def test_empty_questions_list_returns_none(self):
        self.write(b'{"questions":[]}')
        self.assertIsNone(self.state())

    def test_missing_race_returns_none(self):
        self.write(self.valid())
        with patch.object(ai, 'read_record', return_value=None):
            self.assertIsNone(self.state())

    def test_owner_reader_callback_route_is_preserved(self):
        owner = SimpleNamespace(state=self.root, read_file=lambda path, missing=None: self.valid({'a': {}}))
        with patch.object(records, 'read', side_effect=AssertionError('fallback used')):
            self.assertEqual(ai._clarification_state(owner), {'a': {}})


if __name__ == '__main__':
    unittest.main()
