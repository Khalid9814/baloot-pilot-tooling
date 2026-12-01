"""Bounded and strict snapshots for durable merge publication attempts."""
import json
import os
import errno
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import merge_record as writer


class AttemptBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.directory = self.state / 'merge-record-attempts'
        self.directory.mkdir()
        self.head = 'a' * 40
        self.value = dict(pr=7, head=self.head, body_sha256='b' * 64, phase='deferred')
        self.raw = json.dumps(self.value, sort_keys=True)
        self.current = self.directory / f'7-{self.head}-{writer.sha(self.raw.encode())}.json'
        self.comments = [dict(body=self.raw, id=1, html_url='url')]
        self.p = writer.provider(repo=self.state, state=self.state)
        self.p.published = lambda _ref: self.value

    def invoke(self):
        with patch.object(writer, 'review_reference', return_value=('url', 1, 'stamp')):
            return writer.publish(7, self.value, list(self.comments), self.p)

    def refusal(self, message, *, threaded=False):
        calls = []
        with patch.object(writer, 'api', side_effect=lambda *a, **k: calls.append(a)):
            if threaded:
                result = []
                thread = threading.Thread(target=lambda: self._capture(result), daemon=True)
                thread.start()
                thread.join(2)
                self.assertFalse(thread.is_alive())
                self.assertEqual(result, [message])
            else:
                with self.assertRaises(ValueError) as caught:
                    self.invoke()
                self.assertEqual(str(caught.exception), message)
        self.assertEqual(calls, [])

    def _capture(self, result):
        try:
            self.invoke()
        except Exception as error:
            result.append(str(error))

    def write_current(self, raw):
        self.current.write_bytes(raw)

    def test_attempt_limit_is_65536_literal(self):
        self.assertEqual(writer.ATTEMPT_MAX_BYTES, 65536)

    def test_current_attempt_exact_cap_is_accepted(self):
        base = dict(pr=7, head=self.head, body_sha256=writer.sha(self.raw.encode()), phase='observed')
        encoded = json.dumps(base).encode()
        self.write_current(encoded + b' ' * (65536 - len(encoded)))
        self.assertEqual(self.invoke(), {'published_url': 'url', 'published_sha256': writer.sha(self.raw.encode()),
                                         'comment_id': 1, 'updated_at': 'stamp'})

    def test_prior_attempt_exact_cap_is_accepted(self):
        base = dict(pr=7, head=self.head, body_sha256='b' * 64, phase='deferred')
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        encoded = json.dumps(base).encode()
        path.write_bytes(encoded + b' ' * (65536 - len(encoded)))
        self.assertIsNotNone(self.invoke())

    def test_current_attempt_cap_plus_one_refuses(self):
        encoded = json.dumps(self.value).encode()
        self.write_current(encoded + b' ' * (65537 - len(encoded)))
        self.refusal(f'regular bounded repair record required: {self.current.name}')

    def test_prior_attempt_cap_plus_one_refuses(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        encoded = json.dumps(dict(pr=7, head=self.head, body_sha256='b' * 64, phase='deferred')).encode()
        path.write_bytes(encoded + b' ' * (65537 - len(encoded)))
        self.refusal(f'regular bounded repair record required: {path.name}')

    def test_missing_current_attempt_starts_new_publication(self):
        self.assertIsNotNone(self.invoke())

    def test_current_attempt_empty_file_is_malformed(self):
        self.write_current(b'')
        self.refusal('merge-record attempt record malformed')

    def test_prior_attempt_empty_file_is_malformed(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        path.write_bytes(b'')
        self.refusal('merge-record attempt record malformed')

    def _invalid_case(self, prior, raw, expected='merge-record attempt record malformed'):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json') if prior else self.current
        path.write_bytes(raw)
        self.refusal(expected)

    def test_current_attempt_invalid_utf8_refuses(self):
        raw = json.dumps({'x': 'PLACEHOLDER'}).encode().replace(b'PLACEHOLDER', b'\xff')
        self._invalid_case(False, raw)

    def test_current_attempt_valid_utf8_twin_is_accepted(self):
        twin = dict(self.value, body_sha256=writer.sha(self.raw.encode()), label='caf\u00e9')
        self.write_current(json.dumps(twin, ensure_ascii=False).encode())
        self.assertIsNotNone(self.invoke())

    def test_prior_attempt_invalid_utf8_refuses(self):
        raw = json.dumps({'x': 'PLACEHOLDER'}).encode().replace(b'PLACEHOLDER', b'\xff')
        self._invalid_case(True, raw)

    def test_prior_attempt_valid_utf8_twin_is_accepted(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        twin = dict(pr=7, head=self.head, body_sha256='b' * 64, phase='deferred', label='caf\u00e9')
        path.write_text(json.dumps(twin, ensure_ascii=False))
        self.assertIsNotNone(self.invoke())

    def test_current_attempt_utf16_refuses(self):
        self._invalid_case(False, json.dumps(self.value).encode('utf-16'))

    def test_prior_attempt_utf16_refuses(self):
        self._invalid_case(True, json.dumps(self.value).encode('utf-16'))

    def test_current_attempt_nonobject_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                self._invalid_case(False, raw)

    def test_prior_attempt_nonobject_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                self._invalid_case(True, raw)

    def test_current_attempt_nested_json_refuses_cleanly(self):
        raw = b'[' * 2000 + b'0' + b']' * 2000
        with patch.object(writer.json, 'loads', side_effect=RecursionError):
            self._invalid_case(False, raw)

    def test_prior_attempt_nested_json_refuses_cleanly(self):
        raw = b'[' * 2000 + b'0' + b']' * 2000
        with patch.object(writer.json, 'loads', side_effect=RecursionError):
            self._invalid_case(True, raw)

    def test_current_attempt_recursion_error_is_malformed(self):
        self.write_current(self.raw.encode())
        with patch.object(writer.json, 'loads', side_effect=RecursionError):
            with self.assertRaises(ValueError) as caught:
                writer.read_attempt(self.current)
        self.assertEqual(str(caught.exception), 'merge-record attempt record malformed')

    def test_prior_attempt_recursion_error_is_malformed(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        path.write_bytes(self.raw.encode())
        with patch.object(writer.json, 'loads', side_effect=RecursionError):
            with self.assertRaises(ValueError) as caught:
                writer.read_attempt(path, prior=True)
        self.assertEqual(str(caught.exception), 'merge-record attempt record malformed')

    def test_current_attempt_100000_depth_refuses_at_byte_cap(self):
        self._invalid_case(False, b'[' * 100000 + b'0' + b']' * 100000,
                          f'regular bounded repair record required: {self.current.name}')

    def test_prior_attempt_100000_depth_refuses_at_byte_cap(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        self._invalid_case(True, b'[' * 100000 + b'0' + b']' * 100000,
                          f'regular bounded repair record required: {path.name}')

    def test_current_attempt_truncated_json_refuses(self):
        self._invalid_case(False, b'{')

    def test_prior_attempt_truncated_json_refuses(self):
        self._invalid_case(True, b'{')

    def test_current_attempt_bom_json_refuses(self):
        self._invalid_case(False, b'\xef\xbb\xbf' + self.raw.encode())

    def test_prior_attempt_bom_json_refuses(self):
        self._invalid_case(True, b'\xef\xbb\xbf' + self.raw.encode())

    def test_current_attempt_symlink_refuses(self):
        target = self.state / 'target'
        target.write_text(self.raw)
        self.current.symlink_to(target)
        self.refusal('symlink merge-record attempt state')

    def test_current_attempt_dangling_symlink_refuses(self):
        self.current.symlink_to(self.state / 'missing')
        self.refusal('symlink merge-record attempt state')

    def test_prior_attempt_symlink_refuses(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        path.symlink_to(self.current)
        self.refusal('symlink prior merge-record attempt')

    def test_prior_attempt_dangling_symlink_refuses(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        path.symlink_to(self.state / 'missing')
        self.refusal('symlink prior merge-record attempt')

    def test_current_attempt_directory_refuses(self):
        self.current.mkdir()
        self.refusal(f'regular bounded repair record required: {self.current.name}')

    def test_prior_attempt_directory_refuses(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        path.mkdir()
        self.refusal(f'regular bounded repair record required: {path.name}')

    def test_current_attempt_fifo_refuses_without_blocking(self):
        os.mkfifo(self.current)
        self.refusal(f'regular bounded repair record required: {self.current.name}', threaded=True)

    def test_prior_attempt_fifo_refuses_without_blocking(self):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        os.mkfifo(path)
        self.refusal(f'regular bounded repair record required: {path.name}', threaded=True)

    def test_current_attempt_growth_error_propagates(self):
        self.write_current(self.raw.encode())
        self.reader_error('repair record exceeds byte limit', False)

    def test_prior_attempt_growth_error_propagates(self):
        self.reader_error('repair record exceeds byte limit', True)

    def test_current_attempt_changed_error_propagates(self):
        self.write_current(self.raw.encode())
        self.reader_error('repair record changed during read', False)

    def test_prior_attempt_changed_error_propagates(self):
        self.reader_error('repair record changed during read', True)

    def reader_error(self, message, prior):
        path = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json') if prior else self.current
        if prior:
            path.write_text(json.dumps(dict(pr=7, head=self.head, body_sha256='b' * 64, phase='deferred')))
        calls = []
        with patch.object(writer, 'read', side_effect=ValueError(message)), \
                patch.object(writer, 'api', side_effect=lambda *a, **k: calls.append(a)):
            with self.assertRaises(ValueError) as caught:
                self.invoke()
        self.assertEqual(str(caught.exception), message)
        self.assertEqual(calls, [])

    def test_current_symlink_refusal_follows_uncertain_prior_reconciliation(self):
        prior = self.directory / (f'7-{self.head}-' + 'c' * 64 + '.json')
        visible_body = 'uncertain prior comment'
        prior.write_text(json.dumps(dict(pr=7, head=self.head,
                                         body_sha256=writer.sha(visible_body.encode()), phase='uncertain')))
        target = self.state / 'target'
        target.write_text(self.raw)
        self.current.symlink_to(target)
        with patch.object(writer, 'comments_for', return_value=[dict(body=visible_body, id=9)]):
            with self.assertRaises(ValueError) as caught:
                self.invoke()
        self.assertEqual(str(caught.exception), 'symlink merge-record attempt state')
        self.assertEqual(json.loads(prior.read_text())['phase'], 'observed')

    def test_current_attempt_symlink_reader_errno_maps_to_existing_message(self):
        with patch.object(writer, 'read', side_effect=OSError(errno.ELOOP, 'loop')):
            with self.assertRaises(ValueError) as caught:
                writer.read_attempt(self.current)
        self.assertEqual(str(caught.exception), 'symlink merge-record attempt state')

    def test_unreadable_attempt_record_propagates_for_current_and_prior(self):
        for prior in (False, True):
            with self.subTest(prior=prior):
                error = PermissionError(errno.EACCES, 'denied')
                with patch.object(writer, 'read', side_effect=error):
                    with self.assertRaises(PermissionError) as caught:
                        writer.read_attempt(self.current, prior=prior)
                self.assertIs(caught.exception, error)


if __name__ == '__main__':
    unittest.main()
