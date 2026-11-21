"""Bounded, single-capture handling of the deferred remedy registry."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plan_remedy as remedy


class DeferredRecordBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.path = self.state/'plan-remedy-deferred.json'

    def clear(self):
        remedy.clear_deferral(self.state, 'S1', 'WRITE')

    def refusal(self, raw, message):
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, '^'+message+'$'):
            self.clear()
        self.assertEqual(self.path.read_bytes(), raw)

    def test_missing_state_is_noop(self):
        self.clear()
        self.assertFalse(self.path.exists())

    def test_removal_preserves_unrelated_keys_and_writes_when_absent(self):
        self.path.write_text(json.dumps({'S1:WRITE': 1, 'other': 2}))
        self.clear()
        self.assertEqual(json.loads(self.path.read_text()), {'other': 2})
        self.clear()
        self.assertEqual(json.loads(self.path.read_text()), {'other': 2})

    def test_symlink_is_refused_without_changing_target(self):
        target = self.state/'target'
        target.write_bytes(b'{"S1:WRITE":1}')
        self.path.symlink_to(target)
        with self.assertRaisesRegex(ValueError, '^deferred registry refuses symlink$'):
            self.clear()
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), b'{"S1:WRITE":1}')

    def test_fifo_is_refused_without_blocking(self):
        os.mkfifo(self.path)
        with patch.object(remedy, 'atomic_json', side_effect=AssertionError('writer called')):
            with self.assertRaisesRegex(ValueError, '^deferred registry is not a regular file$'):
                self.clear()

    def test_cap_plus_one_is_refused(self):
        self.refusal(b' '*65537, 'deferred registry exceeds 65536 bytes')

    def test_malformed_and_trailing_json_are_refused(self):
        for raw in (b'{', b'{"S1:WRITE":1} {}'):
            with self.subTest(raw=raw):
                self.refusal(raw, 'invalid deferred registry JSON')

    def test_non_object_json_is_refused(self):
        self.refusal(b'[]', 'invalid deferred registry: expected object')

    def test_recursion_error_is_mapped_without_rewrite(self):
        self.refusal(b'['*20000, 'invalid deferred registry JSON')

    def test_uses_captured_map_after_path_is_swapped(self):
        captured = b'{"S1:WRITE":true,"from_capture":1}'
        replacement = b'{"replacement":2}'
        self.path.write_bytes(captured)
        real_read = os.read
        swapped = False

        def read_then_swap(fd, size):
            nonlocal swapped
            result = real_read(fd, size)
            if result and not swapped:
                swapped = True
                temp = self.state/'replacement'
                temp.write_bytes(replacement)
                os.replace(temp, self.path)
            return result

        with patch('plan_remedy_parts.deferred_state.os.read', side_effect=read_then_swap):
            self.clear()
        self.assertTrue(swapped)
        self.assertEqual(json.loads(self.path.read_text()), {'from_capture': 1})


if __name__ == '__main__':
    unittest.main()
