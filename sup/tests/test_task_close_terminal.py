"""Terminal Task close identity and durable custody contracts."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from task_close import close, records, source_profile, source_profiles


class TaskCloseTerminalTests(unittest.TestCase):
    def test_minimum_is_exact_current_package_plus_close(self):
        expected = {'__init__', 'go', 'go_support', 'identity', 'records',
                    'source_profile', 'source_profiles', 'close'}
        self.assertEqual(set(source_profile._MINIMUM['sup/task_close']), expected)
        for name in expected:
            self.assertTrue((SUP / 'task_close' / (name + '.py')).is_file())

    def test_old_retained_source_profile_still_loads(self):
        profile = {
            'schema': 'task-source-profile/v2',
            'files': {
                'sup/task_close/go.py': '1' * 64,
                'sup/task_close/identity.py': '2' * 64,
                'sup/task_close/records.py': '3' * 64,
                'sup/task_close/source_profile.py': '4' * 64,
                'sup/task_close/source_profiles.py': '5' * 64,
            },
            'modes': {name: 292 for name in (
                'sup/task_close/go.py', 'sup/task_close/identity.py',
                'sup/task_close/records.py', 'sup/task_close/source_profile.py',
                'sup/task_close/source_profiles.py')},
            'types': {name: 'file' for name in (
                'sup/task_close/go.py', 'sup/task_close/identity.py',
                'sup/task_close/records.py', 'sup/task_close/source_profile.py',
                'sup/task_close/source_profiles.py')},
            'digest': '9a1490514ac4ea099fa7938d19946936b436b66b10021ad744992fb4055e18c0',
        }
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            target = source_profiles.path(state, profile['digest'])
            target.parent.mkdir(parents=True)
            target.write_text(__import__('json').dumps(profile))
            row = {'source_profile_ref': {'schema': source_profiles.SCHEMA,
                                          'digest': profile['digest']}}
            with mock.patch.object(source_profile, 'capture', side_effect=AssertionError):
                self.assertEqual(source_profiles.load(state, row), profile)

    def test_uncertain_remote_observation_retains_custody(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with mock.patch.object(close.identity, 'observe', side_effect=OSError('offline')):
                with self.assertRaisesRegex(
                        ValueError, '^terminal remote observation uncertain; custody retained$'):
                    close.reconcile(state, '/unused', 17, wake=lambda _: None)
            self.assertFalse((state / '.task-close').exists())

    def test_positive_pr_is_required_before_remote_observation(self):
        with mock.patch.object(close.identity, 'observe', side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, '^positive terminal PR number required$'):
                close.reconcile(Path('/unused'), '/unused', 0)


if __name__ == '__main__':
    unittest.main()
