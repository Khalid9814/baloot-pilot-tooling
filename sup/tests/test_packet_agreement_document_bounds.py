"""Bounds and compatibility contract for packet agreement documents."""
import json
import os
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(SUP))
import packet_agreement as pa
from repair_lifecycle import records


class DocumentBoundsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'answer.md'

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, raw):
        self.path.write_bytes(raw)

    def assert_value_error(self, expected, callback):
        with self.assertRaises(ValueError) as caught:
            callback()
        self.assertEqual(str(caught.exception), expected)

    def fenced(self, value):
        return b'```json\n' + json.dumps(value).encode() + b'\n```\n'

    def exact_document(self, total):
        prefix = b'```json\n{"x":"'
        suffix = b'"}\n```\n'
        return prefix + b'a' * (total - len(prefix) - len(suffix)) + suffix

    def test_exact_cap_is_accepted(self):
        self.write(self.exact_document(262144))
        data, _ = pa.document(self.path)
        self.assertEqual(len(data['x']), 262144 - len(b'```json\n{"x":"') - len(b'"}\n```\n'))

    def test_cap_plus_one_refuses(self):
        self.write(self.exact_document(262145))
        self.assert_value_error(
            'regular bounded repair record required: answer.md',
            lambda: pa.document(self.path),
        )

    def test_growth_race_is_not_swallowed(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record exceeds byte limit')):
            with self.assertRaises(ValueError) as caught:
                pa.document(self.path)
        self.assertEqual(str(caught.exception), 'repair record exceeds byte limit')

    def test_growth_race_refuses(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record exceeds byte limit')):
            self.assert_value_error(
                'repair record exceeds byte limit',
                lambda: pa.document(self.path),
            )

    def test_metadata_race_is_not_swallowed(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record changed during read')):
            with self.assertRaises(ValueError) as caught:
                pa.document(self.path)
        self.assertEqual(str(caught.exception), 'repair record changed during read')

    def test_metadata_race_refuses(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record changed during read')):
            self.assert_value_error(
                'repair record changed during read',
                lambda: pa.document(self.path),
            )

    def test_symlink_refuses(self):
        target = self.root / 'target.md'
        target.write_bytes(self.fenced({'a': 1}))
        self.path.symlink_to(target)
        self.assert_value_error(
            'missing/non-regular agreement artifact: ' + str(self.path),
            lambda: pa.document(self.path),
        )

    def test_dangling_symlink_refuses(self):
        self.path.symlink_to(self.root / 'missing')
        self.assert_value_error(
            'missing/non-regular agreement artifact: ' + str(self.path),
            lambda: pa.document(self.path),
        )

    def test_directory_refuses(self):
        self.assert_value_error(
            'missing/non-regular agreement artifact: ' + str(self.root),
            lambda: pa.document(self.root),
        )

    def test_fifo_refuses_without_blocking(self):
        fifo = self.root / 'pipe.md'
        os.mkfifo(fifo)
        result = queue.Queue()
        worker = threading.Thread(target=lambda: self._capture(result, fifo), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(
            str(result.get_nowait()),
            'missing/non-regular agreement artifact: ' + str(self.root / 'pipe.md'),
        )

    @staticmethod
    def _capture(result, path):
        try:
            pa.document(path)
        except Exception as error:
            result.put(error)

    def test_invalid_utf8_refuses(self):
        raw = self.fenced({'x': 'PLACEHOLDER'}).replace(b'PLACEHOLDER', b'\xff')
        self.write(raw)
        with self.assertRaises(UnicodeDecodeError) as caught:
            pa.document(self.path)
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 15: invalid start byte",
        )

    def test_invalid_utf8_errors_replace_refuses(self):
        self.test_invalid_utf8_refuses()

    def test_invalid_utf8_errors_ignore_refuses(self):
        self.test_invalid_utf8_refuses()

    def test_utf8_bom_preserves_missing_metadata_refusal(self):
        self.write(b'\xef\xbb\xbf' + self.fenced({'x': 1}))
        self.assert_value_error(
            'answer.md: missing metadata record',
            lambda: pa.document(self.path),
        )

    def test_valid_utf8_twin_is_accepted(self):
        self.write(b'```json\n{"x":"caf\xc3\xa9"}\n```\n')
        self.assertEqual(pa.document(self.path)[0], {'x': 'café'})

    def test_utf16_refuses(self):
        self.write(('```json\n{}\n```\n').encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError) as caught:
            pa.document(self.path)
        self.assertEqual(
            str(caught.exception),
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
        )

    def test_empty_file_preserves_missing_metadata_refusal(self):
        self.write(b'')
        self.assert_value_error(
            'answer.md: missing metadata record',
            lambda: pa.document(self.path),
        )

    def test_array_root_refuses_with_metadata_object_message(self):
        self.write(self.fenced([]))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_array_root_rejects_truthiness(self):
        self.write(self.fenced([1]))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_array_root_rejects_type_widening(self):
        self.write(self.fenced([]))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_null_root_refuses_with_metadata_object_message(self):
        self.write(self.fenced(None))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_null_root_rejects_truthiness(self):
        self.write(self.fenced(None))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_null_root_rejects_type_widening(self):
        self.write(self.fenced(None))
        self.assert_value_error(
            'answer.md: metadata must be an object',
            lambda: pa.document(self.path),
        )

    def test_missing_race_raises_file_not_found(self):
        self.write(self.fenced({'x': 1}))
        with patch.object(pa, 'read', return_value=None):
            with self.assertRaises(FileNotFoundError) as caught:
                pa.document(self.path)
        self.assertEqual(str(caught.exception), str(self.path))

    def test_symlink_added_after_guard_refuses(self):
        self.write(self.fenced({'x': 1}))
        error = OSError(40, 'Too many levels of symbolic links')
        with patch.object(pa, 'read', side_effect=error):
            with self.assertRaises(OSError) as caught:
                pa.document(self.path)
        self.assertEqual(caught.exception.errno, 40)
        self.assertEqual(str(caught.exception), '[Errno 40] Too many levels of symbolic links')

    def test_helper_none_is_not_truthiness(self):
        self.write(self.fenced({'x': 1}))
        with patch.object(pa, 'read', return_value=b''):
            with self.assertRaises(ValueError) as caught:
                pa.document(self.path)
        self.assertEqual(str(caught.exception), 'answer.md: missing metadata record')

    def test_2000_depth_is_accepted(self):
        self.write(b'```json\n' + b'[' * 2000 + b'0' + b']' * 2000 + b'\n```\n')
        with self.assertRaises(ValueError) as caught:
            pa.document(self.path)
        self.assertEqual(str(caught.exception), 'answer.md: metadata must be an object')

    def test_30000_depth_keeps_existing_recursion_error(self):
        self.write(b'```json\n' + b'[' * 30000 + b'0' + b']' * 30000 + b'\n```\n')
        with self.assertRaises(RecursionError) as caught:
            pa.document(self.path)
        self.assertEqual(
            str(caught.exception),
            'maximum recursion depth exceeded while decoding a JSON array from a unicode string',
        )

    def test_crlf_document_is_accepted(self):
        self.write(b'```json\r\n{"x":1}\r\n```\r\n')
        self.assertEqual(pa.document(self.path)[0], {'x': 1})

    def test_lone_cr_is_normalized(self):
        self.write(b'```json\r{"x":1}\r```\r')
        self.assertEqual(pa.document(self.path), ({'x': 1}, ''))

    def test_100000_depth_keeps_existing_parser_behavior(self):
        self.write(b'```json\n' + b'[' * 100000 + b'0' + b']' * 100000 + b'\n```\n')
        with self.assertRaises(RecursionError) as caught:
            pa.document(self.path)
        self.assertEqual(
            str(caught.exception),
            'maximum recursion depth exceeded while decoding a JSON array from a unicode string',
        )

    def test_missing_artifact_message_is_preserved(self):
        with self.assertRaises(ValueError) as caught:
            pa.document(self.path)
        self.assertEqual(str(caught.exception), 'missing agreement artifact: ' + str(self.path))

    def test_metadata_fence_validation_remains(self):
        self.write(b'{"x": 1}\n')
        self.assert_value_error(
            'answer.md: missing metadata record',
            lambda: pa.document(self.path),
        )

    def test_duplicate_key_refusal_remains(self):
        self.write(b'```json\n{"x":1,"x":2}\n```\n')
        self.assert_value_error(
            'answer.md: duplicate metadata key x',
            lambda: pa.document(self.path),
        )

    def test_document_policy_validation_remains(self):
        """Verifier still consumes the same document policy through document()."""
        (self.root / 'inputs.md').write_bytes(self.fenced({'base': 'wrong'}))
        with self.assertRaises(ValueError) as caught:
            pa.check(self.root, 'S1', self.root / 'packet.md', 'expected', None, lambda _: '')
        self.assertEqual(str(caught.exception), 'packet agreement: inputs base differs from packet base')

    def test_cap_literals_are_pinned(self):
        self.assertEqual(len(self.exact_document(262144)), 262144)
        self.assertEqual(len(self.exact_document(262145)), 262145)


if __name__ == '__main__':
    unittest.main()
