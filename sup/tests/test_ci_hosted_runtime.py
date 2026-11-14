"""Standalone installation stays usable; hosted installation requires its pin."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class HostedRuntime(unittest.TestCase):
    def invoke(self, hosted):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            tools = root/'bin'
            tools.mkdir()
            # Nothing is installed or fetched: stop at the first Node Python call.
            for name, body in [('sudo', 'exit 0'), ('python3', 'exit 73')]:
                path = tools/name
                path.write_text('#!/bin/sh\n'+body+'\n')
                path.chmod(0o755)
            env = dict(os.environ, HOME=str(root), PATH=str(tools)+':/usr/bin:/bin')
            env.pop('PILOT_CI_PYTHON', None)
            env.pop('GITHUB_ACTIONS', None)
            if hosted:
                env['GITHUB_ACTIONS'] = 'true'
            return subprocess.run(['bash', str(ROOT/'sup/ci/provision.sh'), '--install',
                                   str(ROOT), str(root/'provision')], env=env,
                                  capture_output=True, text=True, timeout=10)

    def test_standalone_reaches_node_without_hosted_python(self):
        result = self.invoke(False)
        self.assertEqual(result.returncode, 73, result.stderr)
        self.assertNotIn('PILOT_CI_PYTHON', result.stderr)

    def test_hosted_missing_python_fails_before_node(self):
        result = self.invoke(True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotEqual(result.returncode, 73)
        self.assertIn('hosted CI requires the pinned Python runtime', result.stderr)
