"""Both reporting tools select their GitHub repository from the profile."""
import contextlib
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from sup.engine.pilot_profile import load


class ProfileTargetsTests(unittest.TestCase):
    def test_profiles_route_github_reads(self):
        for profile, repo in ((None, 'baloot-platform'),
                              ('baloot-platform', 'baloot-platform'),
                              ('baloot-pilot-tooling', 'baloot-pilot-tooling')):
            for script in ('tracker.py', 'sup/ciminutes.py'):
                with self.subTest(profile=profile, script=script):
                    env = dict(os.environ)
                    env.pop('PILOT_PROFILE', None)
                    if profile is not None:
                        env['PILOT_PROFILE'] = profile
                    calls = []

                    def gh(args, **kwargs):
                        calls.append(args)
                        body = '{"body": "fixture"}' if script == 'tracker.py' else '[]'
                        return subprocess.CompletedProcess(args, 0, stdout=body)

                    with patch.dict(os.environ, env, clear=True), \
                            patch.object(sys, 'argv', [script, '2026-11-03T21:00:00Z']), \
                            patch('subprocess.run', side_effect=gh), \
                            contextlib.redirect_stdout(io.StringIO()):
                        module = runpy.run_path(str(ROOT / script))
                        if script == 'tracker.py':
                            module['load_parts']()
                    self.assertEqual(module['R'], f'Khalid9814/{repo}')
                    self.assertTrue(calls)
                    for args in calls:
                        self.assertTrue(any(f'repos/Khalid9814/{repo}/' in arg
                                            for arg in args), args)

    def test_invalid_profiles_fail_before_github(self):
        for profile in ('missing-profile', '', '../baloot-platform'):
            for script in ('tracker.py', 'sup/ciminutes.py'):
                with self.subTest(profile=profile, script=script), \
                        patch.dict(os.environ, {'PILOT_PROFILE': profile}), \
                        patch('subprocess.run') as gh:
                    with self.assertRaisesRegex(ValueError, 'PILOT_PROFILE'):
                        runpy.run_path(str(ROOT / script))
                    gh.assert_not_called()

    def test_missing_repository_is_rejected(self):
        with patch.dict(os.environ, {'PILOT_PROFILE': 'baloot-platform'}), \
                patch('pathlib.Path.read_text', return_value='# empty profile\n'):
            with self.assertRaisesRegex(ValueError, 'PILOT_PRODUCT_REPO'):
                load()

    def test_direct_scripts_resolve_loader_outside_repository(self):
        env = dict(os.environ, PILOT_PROFILE='missing-profile')
        env.pop('PYTHONPATH', None)
        for script in ('tracker.py', 'sup/ciminutes.py'):
            with self.subTest(script=script):
                result = subprocess.run(
                    [sys.executable, str(ROOT / script)], cwd='/tmp', env=env,
                    capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Unknown PILOT_PROFILE', result.stderr)
                self.assertNotIn('ModuleNotFoundError', result.stderr)


if __name__ == '__main__':
    unittest.main()
