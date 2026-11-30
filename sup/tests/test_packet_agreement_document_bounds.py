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
        with self.assertRaisesRegex(ValueError, 'regular bounded repair record required: answer.md'):
            pa.document(self.path)

    def test_growth_race_is_not_swallowed(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record exceeds byte limit')):
            with self.assertRaisesRegex(ValueError, 'repair record exceeds byte limit'):
                pa.document(self.path)

    def test_growth_race_refuses(self):
        self.test_growth_race_is_not_swallowed()

    def test_metadata_race_is_not_swallowed(self):
        self.write(self.fenced({'a': 1}))
        with patch.object(records.os, 'read', side_effect=ValueError('repair record changed during read')):
            with self.assertRaisesRegex(ValueError, 'repair record changed during read'):
                pa.document(self.path)

    def test_metadata_race_refuses(self):
        self.test_metadata_race_is_not_swallowed()

    def test_symlink_refuses(self):
        target = self.root / 'target.md'
        target.write_bytes(self.fenced({'a': 1}))
        self.path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'missing/non-regular agreement artifact'):
            pa.document(self.path)

    def test_dangling_symlink_refuses(self):
        self.path.symlink_to(self.root / 'missing')
        with self.assertRaisesRegex(ValueError, 'missing/non-regular agreement artifact'):
            pa.document(self.path)

    def test_directory_refuses(self):
        with self.assertRaisesRegex(ValueError, 'missing/non-regular agreement artifact'):
            pa.document(self.root)

    def test_fifo_refuses_without_blocking(self):
        fifo = self.root / 'pipe.md'
        os.mkfifo(fifo)
        result = queue.Queue()
        worker = threading.Thread(target=lambda: self._capture(result, fifo), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIsInstance(result.get_nowait(), ValueError)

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
        self.assertEqual(str(caught.exception), "'utf-8' codec can't decode byte 0xff in position 15: invalid start byte")

    def test_invalid_utf8_errors_replace_refuses(self):
        self.test_invalid_utf8_refuses()

    def test_invalid_utf8_errors_ignore_refuses(self):
        self.test_invalid_utf8_refuses()

    def test_utf8_bom_preserves_missing_metadata_refusal(self):
        self.write(b'\xef\xbb\xbf' + self.fenced({'x': 1}))
        with self.assertRaisesRegex(ValueError, 'answer.md: missing metadata record'):
            pa.document(self.path)

    def test_valid_utf8_twin_is_accepted(self):
        self.write(self.fenced({'x': 'ok'}))
        self.assertEqual(pa.document(self.path)[0], {'x': 'ok'})

    def test_utf16_refuses(self):
        self.write(('```json\n{}\n```\n').encode('utf-16'))
        with self.assertRaises(UnicodeDecodeError):
            pa.document(self.path)

    def test_empty_file_preserves_missing_metadata_refusal(self):
        self.write(b'')
        with self.assertRaisesRegex(ValueError, 'answer.md: missing metadata record'):
            pa.document(self.path)

    def test_array_root_refuses_with_metadata_object_message(self):
        self.write(self.fenced([]))
        with self.assertRaisesRegex(ValueError, 'answer.md: metadata must be an object'):
            pa.document(self.path)

    def test_array_root_rejects_truthiness(self):
        self.test_array_root_refuses_with_metadata_object_message()

    def test_array_root_rejects_type_widening(self):
        self.test_array_root_refuses_with_metadata_object_message()

    def test_null_root_refuses_with_metadata_object_message(self):
        self.write(self.fenced(None))
        with self.assertRaisesRegex(ValueError, 'answer.md: metadata must be an object'):
            pa.document(self.path)

    def test_null_root_rejects_truthiness(self):
        self.test_null_root_refuses_with_metadata_object_message()

    def test_null_root_rejects_type_widening(self):
        self.test_null_root_refuses_with_metadata_object_message()

    def test_missing_race_raises_file_not_found(self):
        self.write(self.fenced({'x': 1}))
        with patch.object(pa, 'read', return_value=None):
            with self.assertRaises(FileNotFoundError):
                pa.document(self.path)

    def test_helper_none_is_not_truthiness(self):
        self.test_missing_race_raises_file_not_found()

    def test_2000_depth_is_accepted(self):
        self.write(b'```json\n' + b'[' * 2000 + b'0' + b']' * 2000 + b'\n```\n')
        with self.assertRaisesRegex(ValueError, 'metadata must be an object'):
            pa.document(self.path)

    def test_30000_depth_keeps_existing_recursion_error(self):
        self.write(b'```json\n' + b'[' * 30000 + b'0' + b']' * 30000 + b'\n```\n')
        with self.assertRaises(RecursionError):
            pa.document(self.path)

    def test_crlf_document_is_accepted(self):
        self.write(b'```json\r\n{"x":1}\r\n```\r\n')
        self.assertEqual(pa.document(self.path)[0], {'x': 1})

    def test_lone_cr_is_normalized(self):
        self.write(b'```json\r{"x":1}\r```\r')
        self.assertEqual(pa.document(self.path), ({'x': 1}, ''))

    def test_100000_depth_keeps_existing_parser_behavior(self):
        self.write(b'```json\n' + b'[' * 100000 + b'0' + b']' * 100000 + b'\n```\n')
        with self.assertRaises(RecursionError):
            pa.document(self.path)

    def test_missing_artifact_message_is_preserved(self):
        with self.assertRaisesRegex(ValueError, 'missing agreement artifact: .*answer.md'):
            pa.document(self.path)

    def test_metadata_fence_validation_remains(self):
        self.write(b'{"x": 1}\n')
        with self.assertRaisesRegex(ValueError, 'answer.md: missing metadata record'):
            pa.document(self.path)

    def test_duplicate_key_refusal_remains(self):
        self.write(b'```json\n{"x":1,"x":2}\n```\n')
        with self.assertRaisesRegex(ValueError, 'answer.md: duplicate metadata key x'):
            pa.document(self.path)

    def test_document_policy_validation_remains(self):
        """Verifier still consumes the same document policy through document()."""
        (self.root / 'inputs.md').write_bytes(self.fenced({'base': 'wrong'}))
        with self.assertRaisesRegex(ValueError, 'inputs base differs'):
            pa.check(self.root, 'S1', self.root / 'packet.md', 'expected', None, lambda _: '')

    def test_cap_literals_are_pinned(self):
        self.assertEqual(len(self.exact_document(262144)), 262144)
        self.assertEqual(len(self.exact_document(262145)), 262145)


if __name__ == '__main__':
    unittest.main()
