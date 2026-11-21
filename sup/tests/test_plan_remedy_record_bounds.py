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
from plan_remedy_parts import deferred_state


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


class WaitReceiptBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.directory = self.state/'plan-remedy-waits'
        self.directory.mkdir()
        self.target = self.directory/'S1.json'
        self.slice = {'slice_id': 'S1'}
        self.request = {'request': 'WRITE', 'why': 'check',
                        'packet': str(self.state/'plan-packets/S1.md')}

    def write_expected(self, *, binding=None):
        return remedy.supervisor_wait(self.state, self.slice, self.request,
                                      binding=binding)

    def assert_repaired(self, expected):
        self.assertTrue(self.target.is_file())
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(json.loads(self.target.read_text()), expected)
        row = json.loads(self.target.read_text())
        wait_id = row.pop('wait_id')
        self.assertEqual(wait_id, remedy.digest(row))

    def test_wait_preserves_equal_shape2_receipt_bytes_and_mtime(self):
        binding = {'slice': {}, 'request': 'REWRITE', 'packet': None, 'scope': {},
                   'base': 'main', 'evidence': None, 'tooling': {},
                   'agreement_signature': None}
        expected = self.write_expected(binding=binding)
        raw = json.dumps(expected, indent=2).encode()+b'\n'
        self.target.write_bytes(raw)
        before = self.target.stat().st_mtime_ns
        remedy.supervisor_wait(self.state, self.slice, self.request, binding=binding)
        self.assertEqual(self.target.read_bytes(), raw)
        self.assertEqual(self.target.stat().st_mtime_ns, before)

    def test_wait_replaces_equal_over_limit_receipt(self):
        expected = self.write_expected()
        fixture = json.dumps(expected, sort_keys=True).encode()
        self.assertLessEqual(len(fixture), 65536)
        raw = fixture+b' '*(65537-len(fixture))
        self.target.write_bytes(raw)
        self.assertEqual(json.loads(self.target.read_bytes()[:65537]), expected)
        self.write_expected()
        self.assert_repaired(expected)
        self.assertNotEqual(self.target.read_bytes(), raw)
        self.assertLessEqual(self.target.stat().st_size, 65536)

    def test_wait_replaces_symlinked_equal_receipt(self):
        expected = self.write_expected()
        referent = self.state/'referent.json'
        referent.write_text(json.dumps(expected))
        self.target.unlink()
        self.target.symlink_to(referent)
        self.write_expected()
        self.assert_repaired(expected)
        self.assertEqual(json.loads(referent.read_text()), expected)

    def test_wait_replaces_prefilled_fifo(self):
        expected = self.write_expected()
        self.target.unlink()
        os.mkfifo(self.target)
        fd = os.open(self.target, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(fd, json.dumps(expected).encode())
            self.write_expected()
        finally:
            os.close(fd)
        self.assert_repaired(expected)

    def test_wait_replaces_equal_wrong_type(self):
        expected = self.write_expected()
        wrong = dict(expected, version=2.0)
        self.target.write_text(json.dumps(wrong))
        self.write_expected()
        self.assert_repaired(expected)

    def test_wait_uses_snapshot_after_capture_returns(self):
        expected = self.write_expected()
        captured = dict(expected, reason='captured unequal row')
        captured['wait_id'] = remedy.digest({k: v for k, v in captured.items()
                                             if k != 'wait_id'})
        self.target.write_text(json.dumps(captured))
        real_capture = deferred_state.capture_wait_receipt
        swapped_inode = []

        def capture_then_swap(path):
            raw = real_capture(path)
            replacement = self.state/'replacement.json'
            replacement.write_text(json.dumps(expected))
            os.replace(replacement, path)
            swapped_inode.append(path.stat().st_ino)
            return raw

        with patch.object(deferred_state, 'capture_wait_receipt', side_effect=capture_then_swap):
            self.write_expected()
        self.assert_repaired(expected)
        self.assertNotEqual(self.target.stat().st_ino, swapped_inode[0])

    def test_capture_refusals_are_named(self):
        cases = (
            ('symlink', 'wait receipt refuses symlink'),
            ('fifo', 'wait receipt is not a regular file'),
            ('large', 'wait receipt exceeds 65536 bytes'),
        )
        for kind, message in cases:
            with self.subTest(kind=kind):
                if self.target.exists() or self.target.is_symlink():
                    self.target.unlink()
                if kind == 'symlink':
                    referent = self.state/'referent'
                    referent.write_bytes(b'{}')
                    self.target.symlink_to(referent)
                elif kind == 'fifo':
                    os.mkfifo(self.target)
                else:
                    self.target.write_bytes(b' '*65537)
                with self.assertRaisesRegex(ValueError, '^'+message+'$'):
                    deferred_state.capture_wait_receipt(self.target)

    def test_parse_and_schema_refusals_are_named(self):
        malformed = self.state/'malformed.json'
        malformed.write_bytes(b'{')
        for raw in (b'{', b'['*20000):
            malformed.write_bytes(raw)
            with self.subTest(raw_length=len(raw)):
                with self.assertRaisesRegex(ValueError, '^invalid wait receipt JSON$'):
                    deferred_state.read_wait_receipt(malformed)
        expected = self.write_expected()
        bad = self.state/'bad-schema.json'
        bad.write_text(json.dumps({'unexpected': 1}))
        with self.assertRaisesRegex(ValueError, '^wait receipt schema invalid$'):
            deferred_state.read_wait_receipt(bad)
        nested_path = self.state/'nested.json'
        for depth in (1200, 5000):
            with self.subTest(depth=depth):
                nested = dict(expected)
                nested['binding'] = {
                    'slice': {}, 'request': 'REWRITE', 'packet': None,
                    'scope': {}, 'base': 'main', 'evidence': None,
                    'tooling': {}, 'agreement_signature': None,
                }
                value = None
                for _ in range(depth):
                    value = [value]
                nested['binding']['slice']['deep'] = value
                old_limit = sys.getrecursionlimit()
                try:
                    if old_limit < 10000:
                        sys.setrecursionlimit(10000)
                    raw = json.dumps(nested).encode()
                finally:
                    if old_limit < 10000:
                        sys.setrecursionlimit(old_limit)
                self.assertLessEqual(len(raw), 65536)
                nested_path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, '^wait receipt schema invalid$'):
                    deferred_state.read_wait_receipt(nested_path)

    def test_wait_replaces_malformed_and_schema_invalid_receipts(self):
        expected = self.write_expected()
        for raw in (b'{', json.dumps(dict(expected, version=2.0)).encode()):
            with self.subTest(raw=raw[:20]):
                self.target.write_bytes(raw)
                self.write_expected()
                self.assert_repaired(expected)


if __name__ == '__main__':
    unittest.main()
