"""Project profile loader: defaults, validation and shell export."""
import os
import ast
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup' / 'engine'))
import pilot_profile  # noqa: E402

LEGACY = {
    'PILOT_PROFILE_NAME': 'baloot-platform',
    'PILOT_PRODUCT_REPO': 'Khalid9814/baloot-platform',
    'PILOT_PRODUCT_DIR': '/home/khalid/work/baloot-platform',
    'PILOT_HOME': '/home/khalid/work/baloot-autopilot3',
    'PILOT_STATE_DIR': '/home/khalid/work/baloot-autopilot3/baloot-state',
    'PILOT_LOG_FILE': '/home/khalid/work/baloot-autopilot3/baloot-log.txt',
    'PILOT_OWNER_CHANNEL': '',
}


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.env = dict(os.environ)
        self.env.pop('PILOT_PROFILE', None)
        self.env.pop('PILOT_PROFILE_DIR', None)

    def load(self, name=None, directory=None):
        saved = dict(os.environ)
        try:
            os.environ.clear()
            os.environ.update(self.env)
            if directory:
                os.environ['PILOT_PROFILE_DIR'] = str(directory)
            return pilot_profile.load(name)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_default_reproduces_legacy_constants(self):
        self.assertEqual(self.load(), LEGACY)

    def test_tooling_profile_targets_this_repository(self):
        values = self.load('baloot-pilot-tooling')
        self.assertEqual(values['PILOT_PRODUCT_REPO'], 'Khalid9814/baloot-pilot-tooling')
        self.assertNotEqual(values['PILOT_HOME'], LEGACY['PILOT_HOME'])
        self.assertNotEqual(values['PILOT_STATE_DIR'], LEGACY['PILOT_STATE_DIR'])

    def test_repository_entries_use_selected_profile(self):
        for relative in ('tracker.py', 'sup/ciminutes.py'):
            tree = ast.parse((ROOT / relative).read_text(encoding='utf-8'))
            assignment = next(node for node in tree.body
                              if isinstance(node, ast.Assign)
                              and any(isinstance(target, ast.Name) and target.id == 'R'
                                      for target in node.targets))
            code = compile(ast.Module(body=[assignment], type_ignores=[]), relative, 'exec')
            for profile, expected in (
                    ('baloot-platform', 'Khalid9814/baloot-platform'),
                    ('baloot-pilot-tooling', 'Khalid9814/baloot-pilot-tooling')):
                with self.subTest(entry=relative, profile=profile):
                    os.environ['PILOT_PROFILE'] = profile
                    try:
                        namespace = {'load_pilot_profile': pilot_profile.load}
                        exec(code, namespace)
                        self.assertEqual(namespace['R'], expected)
                    finally:
                        os.environ.pop('PILOT_PROFILE', None)
            os.environ['PILOT_PROFILE'] = 'missing-profile'
            try:
                with self.assertRaises(pilot_profile.ProfileError):
                    exec(code, {'load_pilot_profile': pilot_profile.load})
            finally:
                os.environ.pop('PILOT_PROFILE', None)

    def test_owner_channel_validation(self):
        good = ''.join(f'{k}={v}\n' for k, v in LEGACY.items() if k != 'PILOT_OWNER_CHANNEL')
        good = good.replace('baloot-platform\n', 'x\n', 1)
        with tempfile.TemporaryDirectory() as directory:
            self.write(directory, 'x', good + 'PILOT_OWNER_CHANNEL=baloot-tooling_bot-1\n')
            self.assertEqual(self.load('x', directory)['PILOT_OWNER_CHANNEL'], 'baloot-tooling_bot-1')
            self.write(directory, 'x', good)
            self.assertEqual(self.load('x', directory)['PILOT_OWNER_CHANNEL'], '')
            for label, channel in (
                ('bad characters', 'baloot.bot'),
                ('overlong', 'a' * 65),
                ('token shaped', '12345:' + 'A' * 20),
            ):
                self.write(directory, 'x', good + f'PILOT_OWNER_CHANNEL={channel}\n')
                with self.subTest(label), self.assertRaises(pilot_profile.ProfileError):
                    self.load('x', directory)
            self.write(directory, 'x', good + 'PILOT_BOT_TOKEN=12345\n')
            with self.assertRaises(pilot_profile.ProfileError):
                self.load('x', directory)

    def write(self, directory, name, body):
        (Path(directory) / (name + '.env')).write_text(body, encoding='utf-8')

    def test_refusals(self):
        good = ''.join(f'{k}={v}\n' for k, v in LEGACY.items()).replace('baloot-platform\n', 'x\n', 1)
        cases = {
            'expansion': good + 'PILOT_EXTRA=$HOME\n',
            'command': good + 'PILOT_EXTRA=`id`\n',
            'duplicate': good + 'PILOT_HOME=/tmp\n',
            'relative': good.replace('PILOT_HOME=/home', 'PILOT_HOME=home'),
            'missing': good.replace('PILOT_LOG_FILE', '#'),
            'badrepo': good.replace('Khalid9814/baloot-platform', 'baloot'),
        }
        with tempfile.TemporaryDirectory() as directory:
            for label, body in cases.items():
                self.write(directory, 'x', body)
                with self.subTest(label), self.assertRaises(pilot_profile.ProfileError):
                    self.load('x', directory)
            self.write(directory, 'x', good)
            self.assertEqual(self.load('x', directory)['PILOT_PROFILE_NAME'], 'x')
            self.write(directory, 'y', good)
            with self.assertRaises(pilot_profile.ProfileError):
                self.load('y', directory)
        for name in ('../x', 'X', ''):
            if name:
                with self.subTest(name), self.assertRaises(pilot_profile.ProfileError):
                    self.load(name)

    def test_shell_export(self):
        script = f'. {ROOT}/sup/engine/pilot-profile.sh && pilot_profile_load && echo "$PILOT_PRODUCT_REPO|$PILOT_HOME|$PILOT_OWNER_CHANNEL"'
        env = dict(self.env, PILOT_PROFILE='baloot-pilot-tooling')
        out = subprocess.run(['bash', '-c', script], env=env, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'Khalid9814/baloot-pilot-tooling|/home/khalid/work/tooling-pilot|')
        bad = subprocess.run(['bash', '-c', f'. {ROOT}/sup/engine/pilot-profile.sh && pilot_profile_load'],
                             env=dict(self.env, PILOT_PROFILE='missing'), capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)


if __name__ == '__main__':
    unittest.main()
