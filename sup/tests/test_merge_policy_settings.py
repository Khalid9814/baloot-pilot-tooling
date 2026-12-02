"""Fail-closed profile and flag readers plus engine hygiene checks."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / 'sup' / 'engine'
sys.path.insert(0, str(ENGINE))
import merge_policy


PROFILE = (
    'PILOT_PROFILE_NAME=x\n'
    'PILOT_PRODUCT_REPO=owner/repo\n'
    'PILOT_PRODUCT_DIR=/tmp/product\n'
    'PILOT_HOME=/tmp/home\n'
    'PILOT_STATE_DIR=/tmp/state\n'
    'PILOT_LOG_FILE=/tmp/log\n'
)


class SettingsReader(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.env = patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def write(self, text):
        (self.directory / 'x.env').write_text(PROFILE + text, encoding='utf-8')

    def test_valid_profile_values_are_read(self):
        for merge_by, reviews in (('owner', '1'), ('pilot', '0'), ('pilot', '1'), ('pilot', '2')):
            self.write(f'PILOT_MERGE_BY={merge_by}\nPILOT_REQUIRED_REVIEWS={reviews}\n')
            with self.subTest(merge_by=merge_by, reviews=reviews):
                self.assertEqual(merge_policy.read_settings('x'), (merge_by, int(reviews)))

    def test_valid_utf8_comment_is_accepted(self):
        self.write('# café\nPILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n')
        self.assertEqual(merge_policy.read_settings('x'), ('pilot', 0))

    def test_profiles_without_keys_parse_identically(self):
        self.write('')
        expected = {
            'PILOT_PROFILE_NAME': 'x', 'PILOT_PRODUCT_REPO': 'owner/repo',
            'PILOT_PRODUCT_DIR': '/tmp/product', 'PILOT_HOME': '/tmp/home',
            'PILOT_STATE_DIR': '/tmp/state', 'PILOT_LOG_FILE': '/tmp/log',
            'PILOT_OWNER_CHANNEL': '',
        }
        import pilot_profile
        self.assertEqual(pilot_profile.load('x'), expected)

    def test_absent_keys_use_safe_values(self):
        for extra, expected in (('', ('owner', 2)),
                                ('PILOT_MERGE_BY=pilot\n', ('pilot', 2)),
                                ('PILOT_REQUIRED_REVIEWS=0\n', ('owner', 0))):
            self.write(extra)
            with self.subTest(extra=extra):
                self.assertEqual(merge_policy.read_settings('x'), expected)

    def test_malformed_key_falls_back_per_key(self):
        cases = (
            ('Pilot', '0', ('owner', 0)), ('PILOT', '0', ('owner', 0)),
            ('own', '0', ('owner', 0)), ('pilotx', '0', ('owner', 0)),
            ('xpilot', '0', ('owner', 0)),
            ('pilot', '3', ('pilot', 2)), ('pilot', '9', ('pilot', 2)),
            ('pilot', '01', ('pilot', 2)), ('pilot', '00', ('pilot', 2)),
            ('pilot', '2x', ('pilot', 2)), ('pilot', '-1', ('pilot', 2)),
            ('pilot', '+1', ('pilot', 2)), ('pilot', '1.0', ('pilot', 2)),
            ('Pilot', '3', ('owner', 2)),
        )
        for merge_by, reviews, expected in cases:
            self.write(f'PILOT_MERGE_BY={merge_by}\nPILOT_REQUIRED_REVIEWS={reviews}\n')
            with self.subTest(merge_by=merge_by, reviews=reviews):
                self.assertEqual(merge_policy.read_settings('x'), expected)

    def test_invalid_profile_forms_give_safe_defaults(self):
        cases = ('missing', 'symlink', 'directory', 'bad-byte', 'utf16', 'duplicate',
                 'empty', 'unknown', 'unrelated-bad-line')
        for case in cases:
            path = self.directory / 'x.env'
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink(missing_ok=True)
            path.write_text(PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n',
                            encoding='utf-8')
            if case == 'missing':
                path.unlink()
            elif case == 'symlink':
                target = self.directory / 'target.env'
                target.write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
                path.unlink()
                os.symlink(target, path)
            elif case == 'directory':
                path.unlink()
                path.mkdir()
            elif case == 'bad-byte':
                path.write_bytes((PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n').encode() + b'\xff')
            elif case == 'utf16':
                path.write_bytes((PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n').encode('utf-16'))
            elif case == 'duplicate':
                path.write_text(PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_MERGE_BY=owner\n'
                                'PILOT_REQUIRED_REVIEWS=0\n', encoding='utf-8')
            elif case == 'empty':
                path.write_text(PROFILE + 'PILOT_MERGE_BY=\nPILOT_REQUIRED_REVIEWS=0\n', encoding='utf-8')
            elif case == 'unknown':
                path.write_text(PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n'
                                'PILOT_UNKNOWN=x\n', encoding='utf-8')
            elif case == 'unrelated-bad-line':
                path.write_text(PROFILE + 'PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\nBAD\n',
                                encoding='utf-8')
            with self.subTest(case=case):
                self.assertEqual(merge_policy.read_settings('x'), ('owner', 2))

    def test_unreadable_profile_gives_safe_defaults(self):
        with patch.object(merge_policy._PROFILE, 'load', side_effect=PermissionError('denied')):
            self.assertEqual(merge_policy.read_settings('x'), ('owner', 2))
        self.write('PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=0\n')
        self.assertEqual(merge_policy.read_settings('x'), ('pilot', 0))

    def test_settings_are_reread_each_call(self):
        self.write('PILOT_MERGE_BY=pilot\nPILOT_REQUIRED_REVIEWS=1\n')
        self.assertEqual(merge_policy.read_settings('x'), ('pilot', 1))
        self.write('PILOT_MERGE_BY=owner\nPILOT_REQUIRED_REVIEWS=2\n')
        self.assertEqual(merge_policy.read_settings('x'), ('owner', 2))


class FlagFile(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)

    def test_flag_only_for_regular_file(self):
        flag = self.state / 'merge-by-pilot.on'
        self.assertFalse(merge_policy.flag_enabled(self.state))
        flag.mkdir()
        self.assertFalse(merge_policy.flag_enabled(self.state))
        flag.rmdir()
        if hasattr(os, 'mkfifo'):
            os.mkfifo(flag)
            self.assertFalse(merge_policy.flag_enabled(self.state))
            flag.unlink()
        target = self.state / 'target'
        target.write_text('', encoding='utf-8')
        os.symlink(target, flag)
        self.assertFalse(merge_policy.flag_enabled(self.state))
        flag.unlink()
        os.symlink(self.state / 'absent', flag)
        self.assertFalse(merge_policy.flag_enabled(self.state))
        flag.unlink()
        (self.state / 'merge-by-pilot.on.bak').write_text('x', encoding='utf-8')
        (self.state / 'findings-adapter.on').write_text('x', encoding='utf-8')
        self.assertFalse(merge_policy.flag_enabled(self.state))
        flag.write_text('', encoding='utf-8')
        self.assertTrue(merge_policy.flag_enabled(self.state))
        flag.write_text('x', encoding='utf-8')
        self.assertTrue(merge_policy.flag_enabled(self.state))

    def test_empty_and_missing_state_are_false(self):
        flag = Path.cwd() / 'merge-by-pilot.on'
        old = Path.cwd()
        with tempfile.TemporaryDirectory() as directory:
            os.chdir(directory)
            try:
                Path('merge-by-pilot.on').write_text('', encoding='utf-8')
                self.assertFalse(merge_policy.flag_enabled(''))
                self.assertFalse(merge_policy.flag_enabled(None))
            finally:
                os.chdir(old)
        self.assertFalse(merge_policy.flag_enabled(self.state / 'missing'))

    def test_nul_in_state_is_false(self):
        self.assertFalse(merge_policy.flag_enabled('a\0b'))


class EngineHygiene(unittest.TestCase):
    def test_flag_name_only_in_policy_module(self):
        for path in ENGINE.rglob('*'):
            if path.is_file() and path.name != 'merge_policy.py':
                with self.subTest(path=path.name):
                    try:
                        source = path.read_text(encoding='utf-8')
                    except UnicodeDecodeError:
                        continue
                    self.assertNotIn('merge-by-pilot.on', source)

    def test_profile_optional_keys_are_not_defaults(self):
        import pilot_profile
        self.assertNotIn('PILOT_MERGE_BY', pilot_profile.parse(PROFILE, 'x'))
        self.assertNotIn('PILOT_REQUIRED_REVIEWS', pilot_profile.parse(PROFILE, 'x'))
