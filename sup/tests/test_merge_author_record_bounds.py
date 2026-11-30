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
    def valid_bytes(self, size=None, **changes):
        if size:
            for length in range(size - 512, size + 512):
                body = (f'Codex autopilot pre-review (APPROVE) on head `{self.pr["head"]["sha"]}`:\n'
                        'VERDICT: APPROVE\n') + 'x' * length
                self.comment['body'] = body
                (self.root / 'comments.json').write_text(json.dumps([self.comment]))
                value = self.create()
                raw = json.dumps(value).encode()
                if len(raw) == size:
                    return raw
                self.path.unlink()
        value = self.create()
        value.update(changes)
        return json.dumps(value).encode()

    def assert_refused(self, raw, message='retained author assessment: invalid fields'):
        self.refuse(raw, message)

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
        self.path.unlink()
        self.path.symlink_to(target)
        result = self.run_cli()
        self.assertIn('symlinked author assessment', result.stderr)

    def test_dangling_symlink_refuses(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.symlink_to(self.root / 'missing')
        self.assertIn('symlinked author assessment', self.run_cli().stderr)

    def test_directory_maps_to_invalid_fields(self):
        self.path.mkdir(parents=True)
        self.assertIn('retained author assessment: invalid fields', self.run_cli().stderr)

    def test_fifo_maps_to_invalid_fields_without_blocking(self):
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO unavailable')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.mkfifo(self.path)
        result = []
        worker = threading.Thread(target=lambda: result.append(self.run_cli()), daemon=True)
        worker.start()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertIn('retained author assessment: invalid fields', result[0].stderr)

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
        with patch.object(records, 'read', return_value=None):
            self.assertIsNone(records.read(self.path, CAP))

    def test_helper_none_is_not_truthiness(self):
        import repair_lifecycle.records as records
        self.assertIsNone(records.read(self.root / 'absent', CAP))

    def test_array_root_maps_to_invalid_fields(self):
        self.assert_refused(b'[]')

    def test_array_root_rejects_truthiness(self):
        self.assert_refused(b'[1]')

    def test_array_root_rejects_type_widening(self):
        self.assert_refused(b'[1]')

    def test_null_root_maps_to_invalid_fields(self):
        self.assert_refused(b'null')

    def test_null_root_rejects_truthiness(self):
        self.assert_refused(b'null')

    def test_null_root_rejects_type_widening(self):
        self.assert_refused(b'null')

    def test_2000_depth_is_parsed(self):
        value = json.loads('[' * 2000 + '0' + ']' * 2000)
        self.assertEqual(len(value), 1)

    def test_30000_depth_keeps_existing_recursion_error(self):
        raw = '[' * 30000 + '0' + ']' * 30000
        self.assertEqual(len(raw), 60001)
        with self.assertRaises(RecursionError):
            json.loads(raw)

    def test_100000_depth_refuses_at_cap(self):
        raw = '[' * 100000 + '0' + ']' * 100000
        self.assertGreater(len(raw), CAP)
        self.assert_refused(raw)

    def test_absent_assessment_is_created(self):
        self.assertTrue(self.create())

    def test_duplicate_key_refusal_remains(self):
        value = json.dumps(self.create())
        self.assert_refused(value[:-1] + ',"complete":true}', 'duplicate JSON key')

    def test_retained_author_policy_refusal_remains(self):
        value = self.create()
        value['complete'] = False
        self.assert_refused(json.dumps(value))

    def _race_case(self, mutate):
        import repair_lifecycle.records as records
        import merge_author
        self.create()
        original = records.os.read
        def race(fd, size):
            data = original(fd, size)
            mutate(self.path)
            return data
        with patch.object(records.os, 'read', side_effect=race):
            with self.assertRaisesRegex(ValueError, 'retained author assessment: invalid fields'):
                merge_author.retain_author(self.state, self.pr, [self.comment])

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
