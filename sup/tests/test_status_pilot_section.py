"""The status snapshot includes the tooling pilot state."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class StatusPilotSection(unittest.TestCase):
    def test_tooling_profile_shows_pilot_state_without_merged_counter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            profiles = root / 'profiles'
            profiles.mkdir()
            state = home / 'state'
            state.mkdir(parents=True)
            (state / 'STOP').touch()
            log = home / 'pilot.log'
            log.write_text('old [tooling-pilot] line\nnew [tooling-pilot] status\n')
            (profiles / 'testp.env').write_text(
                'PILOT_PROFILE_NAME=testp\nPILOT_PRODUCT_REPO=example/repo\n'
                f'PILOT_PRODUCT_DIR={home}/product\nPILOT_HOME={home}\n'
                f'PILOT_STATE_DIR={state}\nPILOT_LOG_FILE={log}\n')
            bins = root / 'bin'
            bins.mkdir()
            gh = bins / 'gh'
            gh.write_text(
                '#!/usr/bin/env python3\n'
                'import sys\n'
                'if "issue" in sys.argv:\n'
                ' print("#12 Tooling issue [pilot:ready]")\n'
                'else:\n print("[]")\n')
            gh.chmod(0o755)
            journalctl = bins / 'journalctl'
            journalctl.write_text('#!/bin/sh\nexit 0\n')
            journalctl.chmod(0o755)
            env = dict(os.environ, PATH=f'{bins}:{os.environ["PATH"]}',
                       PILOT_PROFILE='testp', PILOT_PROFILE_DIR=str(profiles))
            result = subprocess.run(['bash', str(ROOT / 'status.sh')], env=env,
                                    capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('merged_total=n/a', result.stdout)
        self.assertIn('--- pilot', result.stdout)
        self.assertIn('STOP present', result.stdout)
        self.assertIn('new [tooling-pilot] status', result.stdout)
        self.assertIn('#12 Tooling issue [pilot:ready]', result.stdout)


if __name__ == '__main__':
    unittest.main()
