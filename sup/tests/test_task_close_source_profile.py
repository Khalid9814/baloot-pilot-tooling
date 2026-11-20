"""Focused contract tests for the task-close source profile library."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_close import source_profile


def profile(files=None):
    body = {
        'schema': source_profile.SCHEMA,
        'files': files or {'baloot-autopilot3/main.py': 'a' * 64},
        'modes': {'baloot-autopilot3/main.py': 292},
        'types': {'baloot-autopilot3/main.py': 'file'},
    }
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()
    return dict(body, digest=hashlib.sha256(encoded).hexdigest())


class SourceProfileTests(unittest.TestCase):
    def test_require_accepts_matching_profile_and_returns_capture(self):
        expected = profile()
        with mock.patch.object(source_profile, 'capture', return_value=expected) as capture:
            self.assertEqual(expected, source_profile.require({'source_profile': expected}))
        capture.assert_called_once_with()

    def test_require_rejects_missing_or_non_mapping_profile(self):
        for row in (None, {}, {'source_profile': None}, {'source_profile': []}):
            with self.subTest(row=row), self.assertRaises(source_profile.Held):
                source_profile.require(row)

    def test_require_rejects_wrong_shape_or_schema(self):
        expected = profile()
        for variant in (
            dict(expected, extra=True),
            dict(expected, schema='task-source-profile/v1'),
        ):
            with self.subTest(variant=variant), self.assertRaises(source_profile.Held):
                source_profile.require({'source_profile': variant})

    def test_require_rejects_malformed_digest(self):
        expected = profile()
        expected['digest'] = '0' * 64
        with self.assertRaisesRegex(source_profile.Held, 'digest malformed'):
            source_profile.require({'source_profile': expected})

    def test_require_rejects_profile_that_differs_from_capture(self):
        expected = profile()
        actual = profile({'baloot-autopilot3/main.py': 'b' * 64})
        with mock.patch.object(source_profile, 'capture', return_value=actual):
            with self.assertRaisesRegex(source_profile.Held, 'differs'):
                source_profile.require({'source_profile': expected})

    def test_require_propagates_capture_refusal(self):
        with tempfile.TemporaryDirectory() as temporary:
            self.assertTrue(Path(temporary).is_dir())
            with mock.patch.object(source_profile, 'capture', side_effect=source_profile.Held('unattested')):
                with self.assertRaisesRegex(source_profile.Held, 'unattested'):
                    source_profile.require({'source_profile': profile()})

    def test_result_is_deterministic(self):
        expected = profile()
        with mock.patch.object(source_profile, 'capture', return_value=expected):
            first = source_profile.require({'source_profile': expected})
            second = source_profile.require({'source_profile': expected})
        self.assertEqual(first, second)
        self.assertEqual(first['digest'], second['digest'])


if __name__ == '__main__':
    unittest.main()
