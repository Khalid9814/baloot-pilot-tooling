"""Path and host identity keys in the project profile loader."""
import contextlib
from io import StringIO
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup' / 'engine'))
import pilot_profile

BASE = """PILOT_PROFILE_NAME=test
PILOT_PRODUCT_REPO=owner/repo
PILOT_PRODUCT_DIR=/srv/product
PILOT_HOME=/srv/home
PILOT_STATE_DIR=/srv/home/state
PILOT_LOG_FILE=/srv/home/log
"""
DEFAULTS = {
    'PILOT_TASKS_DIR': '/home/khalid/work/codex-tasks',
    'PILOT_CODE_ROOT': '/home/khalid/work/baloot-autopilot3',
    'PILOT_HOST_CENTRAL': 'khalidWorks',
    'PILOT_HOST_WORKER': 'sknana',
}


class PilotProfilePathTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def write(self, text, name='test'):
        path = self.directory / f'{name}.env'
        path.write_text(text, encoding='utf-8')
        return path

    def load(self, name='test'):
        with patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory),
                                     'PILOT_PROFILE': name}):
            return pilot_profile.load(name)

    def get(self, key, name='test'):
        with patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory),
                                     'PILOT_PROFILE': name}):
            return pilot_profile.get(key, name)

    def test_defaults_equal_baloot_constants(self):
        self.assertEqual(pilot_profile.DEFAULTS, DEFAULTS)
        with patch.dict(os.environ, clear=True):
            values = pilot_profile.load()
            self.assertEqual(pilot_profile.get('PILOT_TASKS_DIR'), Path(DEFAULTS['PILOT_TASKS_DIR']))
            self.assertEqual(pilot_profile.get('PILOT_CODE_ROOT'), Path(DEFAULTS['PILOT_CODE_ROOT']))
            self.assertEqual(pilot_profile.get('PILOT_HOST_CENTRAL'), 'khalidWorks')
            self.assertEqual(pilot_profile.get('PILOT_HOST_WORKER'), 'sknana')
            self.assertNotIn('PILOT_TASKS_DIR', values)

    def test_default_profile_serves_defaults_without_a_name(self):
        with patch.dict(os.environ, clear=True):
            self.assertEqual(pilot_profile.get('PILOT_HOST_WORKER'), 'sknana')

    def test_valid_values_are_read_and_typed(self):
        extra = ('PILOT_TASKS_DIR=/srv/tasks\nPILOT_CODE_ROOT=/srv/code\n'
                 'PILOT_HOST_CENTRAL=central-1\nPILOT_HOST_WORKER=worker\n')
        self.write(BASE + extra)
        self.assertEqual(self.load()['PILOT_TASKS_DIR'], '/srv/tasks')
        self.assertIsInstance(self.get('PILOT_TASKS_DIR'), Path)
        self.assertEqual(self.get('PILOT_TASKS_DIR'), Path('/srv/tasks'))
        self.assertEqual(self.get('PILOT_HOST_WORKER'), 'worker')
        self.assertIsInstance(self.get('PILOT_HOST_WORKER'), str)

    def test_path_refusals(self):
        bad_values = ('a/b', '/a/../b', '/a//b', '//a', '/a/', '/a/./b', '/')
        for key in ('PILOT_TASKS_DIR', 'PILOT_CODE_ROOT'):
            for value in bad_values:
                self.write(BASE + f'{key}={value}\n')
                with self.subTest(key=key, value=value):
                    with self.assertRaises(pilot_profile.ProfileError) as caught:
                        self.load()
                    self.assertEqual(str(caught.exception),
                                     f'test: {key} must be a canonical absolute path')
        self.write(BASE + 'PILOT_TASKS_DIR=/srv/t-1\n')
        self.assertEqual(self.load()['PILOT_TASKS_DIR'], '/srv/t-1')

    def test_host_refusals(self):
        for key in ('PILOT_HOST_CENTRAL', 'PILOT_HOST_WORKER'):
            for value in ('a_b', 'a.b', '1a', '-a', 'a/b', 'a' * 64):
                self.write(BASE + f'{key}={value}\n')
                with self.subTest(key=key, value=value):
                    with self.assertRaises(pilot_profile.ProfileError) as caught:
                        self.load()
                    self.assertEqual(str(caught.exception), f'test: {key} must be a host name')
        self.write(BASE + 'PILOT_HOST_CENTRAL=' + 'a' * 63 + '\n')
        self.assertEqual(self.load()['PILOT_HOST_CENTRAL'], 'a' * 63)

    def test_hosts_must_differ(self):
        for extra in ('PILOT_HOST_CENTRAL=sknana\n',
                      'PILOT_HOST_WORKER=khalidWorks\n',
                      'PILOT_HOST_CENTRAL=same\nPILOT_HOST_WORKER=same\n'):
            self.write(BASE + extra)
            with self.subTest(extra=extra):
                with self.assertRaises(pilot_profile.ProfileError) as caught:
                    self.load()
                self.assertEqual(
                    str(caught.exception),
                    'test: PILOT_HOST_CENTRAL and PILOT_HOST_WORKER must differ')

    def test_duplicate_new_key_is_refused(self):
        self.write(BASE + 'PILOT_TASKS_DIR=/srv/one\nPILOT_TASKS_DIR=/srv/two\n')
        with self.assertRaises(pilot_profile.ProfileError) as caught:
            self.load()
        self.assertEqual(str(caught.exception), 'test:8: duplicate PILOT_TASKS_DIR')

    def test_unknown_accessor_key_refused(self):
        with self.assertRaisesRegex(pilot_profile.ProfileError,
                                    'unknown profile key: PILOT_HOME'):
            pilot_profile.get('PILOT_HOME', 'test')

    def test_invalid_profiles_never_fall_back_to_defaults(self):
        self.write(BASE + 'PILOT_TASKS_DIR=relative\n')
        with self.assertRaisesRegex(pilot_profile.ProfileError, 'canonical absolute path'):
            self.get('PILOT_TASKS_DIR')
        with self.assertRaisesRegex(pilot_profile.ProfileError, 'profile not found'):
            self.get('PILOT_TASKS_DIR', 'missing')

    def test_default_applies_only_to_absent_keys(self):
        self.write(BASE)
        self.assertEqual(self.get('PILOT_HOST_WORKER'), 'sknana')
        self.write(BASE + 'PILOT_HOST_WORKER=worker\n')
        self.assertEqual(self.get('PILOT_HOST_WORKER'), 'worker')

    def test_environment_selects_the_profile(self):
        self.write(BASE + 'PILOT_HOST_WORKER=worker\n')
        self.write(BASE.replace('test', 'second') + 'PILOT_HOST_WORKER=second-worker\n', 'second')
        with patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory), 'PILOT_PROFILE': 'second'}):
            self.assertEqual(pilot_profile.get('PILOT_HOST_WORKER'), 'second-worker')

    def test_get_uses_explicit_name_when_environment_selects_another_profile(self):
        self.write(BASE.replace('PILOT_PROFILE_NAME=test', 'PILOT_PROFILE_NAME=alpha')
                   + 'PILOT_HOST_WORKER=alpha-worker\n', 'alpha')
        self.write(BASE.replace('PILOT_PROFILE_NAME=test', 'PILOT_PROFILE_NAME=beta')
                   + 'PILOT_HOST_WORKER=beta-worker\n', 'beta')
        with patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory), 'PILOT_PROFILE': 'alpha'}):
            value = pilot_profile.get('PILOT_HOST_WORKER', 'beta')
        self.assertEqual(value, 'beta-worker')
        self.assertNotEqual(value, 'alpha-worker')

    def test_absent_keys_are_not_added_to_load_or_main(self):
        self.write(BASE)
        self.assertNotIn('PILOT_TASKS_DIR', self.load())
        stream = StringIO()
        with patch.dict(os.environ, {'PILOT_PROFILE_DIR': str(self.directory)}):
            with contextlib.redirect_stdout(stream):
                self.assertEqual(pilot_profile.main(['pilot_profile.py', 'test']), 0)
        output = stream.getvalue()
        self.assertNotIn('PILOT_TASKS_DIR=', output)
        self.assertNotIn('PILOT_HOST_WORKER=', output)

    def test_shell_export_carries_explicit_keys_only(self):
        self.write(BASE + 'PILOT_HOST_WORKER=worker\n')
        script = (f'. {ROOT}/sup/engine/pilot-profile.sh && pilot_profile_load && '
                  'printf "%s|%s" "$PILOT_HOST_WORKER" "${PILOT_TASKS_DIR-unset}"')
        env = dict(os.environ, PILOT_PROFILE_DIR=str(self.directory), PILOT_PROFILE='test')
        env.pop('PILOT_TASKS_DIR', None)
        result = subprocess.run(['bash', '-c', script], env=env, capture_output=True,
                                text=True, check=True, timeout=10)
        self.assertEqual(result.stdout, 'worker|unset')

    def test_strict_utf8_is_not_replaced_or_defaulted(self):
        path = self.directory / 'test.env'
        path.write_bytes((BASE + 'PILOT_TASKS_DIR=/srv/').encode() + b'\xff\n')
        with self.assertRaises(UnicodeDecodeError):
            self.get('PILOT_TASKS_DIR')
        path.write_bytes(b'\xff\xfe')
        with self.assertRaises(UnicodeDecodeError):
            self.get('PILOT_TASKS_DIR')

    def test_fifo_is_refused_without_blocking(self):
        path = self.directory / 'test.env'
        os.mkfifo(path)
        caught = []

        def read_profile():
            try:
                self.load()
            except pilot_profile.ProfileError as error:
                caught.append(str(error))

        thread = threading.Thread(target=read_profile, daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(caught, [f'profile not found: {path}'])


if __name__ == '__main__':
    unittest.main()
