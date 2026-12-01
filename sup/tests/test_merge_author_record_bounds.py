"""Byte-bound and decode regressions for retained author assessments."""
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

from sup.tests.test_merge_author_record_validation import RetainedAuthorCLI

CAP = 65536
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class RetainedAuthorBounds(RetainedAuthorCLI):
    def assert_root_rejected_directly(self, value):
        from merge_author import validate_retained_author
        with self.assertRaises(ValueError) as raised:
            validate_retained_author(value, self.pr['number'], self.pr['head']['sha'])
        self.assertEqual(str(raised.exception), 'retained author assessment: invalid fields')

    def valid_bytes(self, size=None, **changes):
        value = self.create()
        value.update(changes)
        if size:
            current = json.dumps(value).encode()
            padding = size - len(current)
            self.assertGreaterEqual(padding, 0)
            self.comment['body'] += 'x' * padding
            (self.root / 'comments.json').write_text(json.dumps([self.comment]))
            self.path.unlink()
            value = self.create()
        return json.dumps(value).encode()

    def assert_refused(self, raw, message='retained author assessment: invalid fields'):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw if isinstance(raw, bytes) else raw.encode())
        before = self.path.read_bytes()
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), f'author evidence refused: {message}')
        self.assertEqual(self.path.read_bytes(), before)

    def test_exact_cap_is_accepted(self):
        raw = self.valid_bytes(CAP)
        self.assertEqual(len(raw), 65536)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw)
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cap_plus_one_refuses(self):
        raw = self.valid_bytes(65537)
        self.assertEqual(len(raw), 65537)
        self.assert_refused(raw)

    def test_symlink_refuses(self):
        self.create()
        target = self.root / 'target'
        target.write_bytes(self.path.read_bytes())
        before = target.read_bytes()
        self.path.unlink()
        self.path.symlink_to(target)
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'author evidence refused: symlinked author assessment')
        self.assertEqual(target.read_bytes(), before)

    def test_dangling_symlink_refuses(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.symlink_to(self.root / 'missing')
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'author evidence refused: symlinked author assessment')
        self.assertTrue(self.path.is_symlink())

    def test_directory_maps_to_invalid_fields(self):
        self.path.mkdir(parents=True)
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(),
                         'author evidence refused: retained author assessment: invalid fields')

    def test_fifo_maps_to_invalid_fields_without_blocking(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO unavailable')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(self.path)
        from repair_lifecycle.records import read
        helper_result = []
        def read_fifo():
            try:
                helper_result.append(read(self.path, 65536))
            except Exception as error:
                helper_result.append(error)
        helper = threading.Thread(target=read_fifo, daemon=True)
        helper.start()
        helper.join(1)
        self.assertFalse(helper.is_alive())
        self.assertIsInstance(helper_result[0], ValueError)
        self.assertEqual(str(helper_result[0]),
                         f'regular bounded repair record required: {self.path.name}')
        result = []
        worker = threading.Thread(target=lambda: result.append(self.run_cli()), daemon=True)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertNotEqual(result[0].returncode, 0)
        self.assertEqual(result[0].stderr.strip(),
                         'author evidence refused: retained author assessment: invalid fields')

    def test_invalid_utf8_maps_to_invalid_fields(self):
        raw = self.valid_bytes().replace(b'checked', b'check\xff', 1)
        self.assert_refused(raw)

    def test_invalid_utf8_errors_replace_refuses(self):
        raw = self.valid_bytes().replace(b'checked', b'check\xff', 1)
        self.assert_refused(raw)

    def test_invalid_utf8_errors_ignore_refuses(self):
        raw = self.valid_bytes().replace(b'checked', b'check\xff', 1)
        self.assert_refused(raw)

    def test_utf8_bom_preserves_invalid_fields(self):
        self.assert_refused(b'\xef\xbb\xbf' + self.valid_bytes())

    def test_valid_utf8_twin_is_accepted(self):
        raw = self.valid_bytes()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw)
        self.assertEqual(self.run_cli().returncode, 0)

    def test_utf16_maps_to_invalid_fields(self):
        self.assert_refused(self.valid_bytes().decode().encode('utf-16'))

    def test_empty_file_maps_to_invalid_fields(self):
        self.assert_refused(b'')

    def test_missing_race_raises_file_not_found(self):
        import repair_lifecycle.records as records
        import merge_author
        self.create()
        with patch.object(records, 'read', return_value=None):
            with self.assertRaises(FileNotFoundError):
                merge_author.retain_author(self.state, self.pr, [self.comment])

    def test_helper_none_is_not_truthiness(self):
        import repair_lifecycle.records as records
        import merge_author
        self.create()
        with patch.object(records, 'read', return_value=b''):
            with self.assertRaises(ValueError) as raised:
                merge_author.retain_author(self.state, self.pr, [self.comment])
        self.assertEqual(str(raised.exception), 'retained author assessment: invalid fields')

    def test_reader_type_error_maps_to_invalid_fields(self):
        import repair_lifecycle.records as records
        import merge_author
        self.create()
        with patch.object(records, 'read', side_effect=TypeError('bad helper result')):
            with self.assertRaises(ValueError) as raised:
                merge_author.retain_author(self.state, self.pr, [self.comment])
        self.assertEqual(str(raised.exception), 'retained author assessment: invalid fields')

    def test_array_root_maps_to_invalid_fields(self):
        self.assert_refused(b'[1]')
        fields = ['complete', 'head', 'authored_by', 'assessment_text', 'source']
        self.assert_root_rejected_directly(fields)

    def test_array_root_rejects_truthiness(self):
        fields = ['complete', 'head', 'authored_by', 'assessment_text', 'source']
        self.assert_root_rejected_directly(fields)

    def test_array_root_rejects_type_widening(self):
        fields = ['complete', 'head', 'authored_by', 'assessment_text', 'source']
        self.assert_root_rejected_directly(fields)

    def test_null_root_maps_to_invalid_fields(self):
        self.assert_refused(b'null')
        self.assert_root_rejected_directly(None)

    def test_null_root_rejects_truthiness(self):
        self.assert_root_rejected_directly(None)

    def test_null_root_rejects_type_widening(self):
        self.assert_root_rejected_directly(None)

    def test_2000_depth_is_parsed(self):
        raw = ('[' * 2000 + ']' * 2000).encode()
        self.assertEqual(len(raw), 4000)
        self.assert_refused(raw)
        import merge_author
        parse = json.loads
        with patch.object(merge_author.json, 'loads', wraps=parse) as parser:
            with self.assertRaisesRegex(ValueError, 'retained author assessment: invalid fields'):
                merge_author.retain_author(self.state, self.pr, [self.comment])
        parser.assert_called_once()

    def test_30000_depth_keeps_existing_recursion_error(self):
        raw = ('[' * 30000 + ']' * 30000).encode()
        self.assertEqual(len(raw), 60000)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(raw)
        before = self.path.read_bytes()
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RecursionError', result.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_100000_depth_refuses_at_cap(self):
        raw = ('[' * 100000 + ']' * 100000).encode()
        self.assertEqual(len(raw), 200000)
        self.assertGreater(len(raw), CAP)
        self.assert_refused(raw)

    def test_absent_assessment_is_created(self):
        self.assertTrue(self.create())

    def test_duplicate_key_refusal_remains(self):
        value = json.dumps(self.create())
        self.assert_refused(
            value[:-1] + ',"complete":true}',
            'retained author assessment: duplicate JSON key',
        )

    def test_retained_author_policy_refusal_remains(self):
        value = self.create()
        value['complete'] = False
        self.assert_refused(json.dumps(value))

    def test_same_retained_assessment_is_idempotent(self):
        expected = self.create()
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.path.read_text()), expected)

    def test_changed_assessment_with_same_comment_id_refuses(self):
        previous = self.create()
        previous['assessment_text'] += ' changed'
        self.path.write_text(json.dumps(previous))
        before = self.path.read_bytes()
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            result.stderr.strip(),
            'author evidence refused: retained author evidence hash differs; '
            'explicit new assessment required',
        )
        self.assertEqual(self.path.read_bytes(), before)

    def test_new_comment_id_refreshes_retained_assessment(self):
        self.create()
        self.comment['id'] = 12
        self.comment['html_url'] = (
            f'https://github.com/Khalid9814/baloot-platform/issues/{self.pr["number"]}'
            '#issuecomment-12'
        )
        (self.root / 'comments.json').write_text(json.dumps([self.comment]))
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.path.read_text())['source']['comment_id'], 12)

    def _race_case(self, mutate):
        import repair_lifecycle.records as records
        import merge_author
        self.create()
        original = records.os.read
        changed = False
        def race(fd, size):
            nonlocal changed
            data = original(fd, size)
            if not changed:
                mutate(self.path)
                changed = True
            return data
        with patch.object(records.os, 'read', side_effect=race):
            with self.assertRaises(ValueError) as raised:
                merge_author.retain_author(self.state, self.pr, [self.comment])
        self.assertEqual(str(raised.exception), 'retained author assessment: invalid fields')

    def test_growth_race_maps_to_invalid_fields(self):
        self._race_case(lambda path: path.write_bytes(path.read_bytes() + b' '))

    def test_growth_race_is_not_swallowed(self):
        self._race_case(lambda path: path.write_bytes(path.read_bytes() + b' '))

    def test_metadata_race_maps_to_invalid_fields(self):
        self._race_case(lambda path: os.utime(path, ns=(1, 1)))

    def test_metadata_race_is_not_swallowed(self):
        self._race_case(lambda path: os.utime(path, ns=(1, 1)))


if __name__ == '__main__':
    unittest.main()
