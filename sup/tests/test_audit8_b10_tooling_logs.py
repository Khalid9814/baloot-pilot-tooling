"""F219: path-qualified log source admissions do not admit runtime logs."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('b10_index', Path(__file__).resolve().parents[1] / 'tooling-index.py')
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)


class FixtureLogs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.root, self.gd = base/'pilot', base/'git'
        self.root.mkdir()
        self.logs = self.root/'sup/tests/fixtures/gate-logs'
        self.logs.mkdir(parents=True)
        subprocess.run(['git', 'init', '--bare', '-q', str(self.gd)], check=True)
        for key, value in [('user.name', 'fixture'), ('user.email', 'fixture@local'), ('commit.gpgsign', 'false')]:
            self.git('config', key, value)
        policy = dict(directories=['.'], prune=['__pycache__'], deny=['*.log', '*.bak*', '*/.env*'],
                      allow=['*.py', 'sup/tests/fixtures/**', 'sup/tests/fixtures/gate-logs/*.log'])
        (self.gd/'tooling-policy.json').write_text(json.dumps(policy))
        self.fixture = self.logs/'kept.log'
        self.fixture.write_text('reviewed gate fixture\n')
        self.git('add', '-f', '--', 'sup/tests/fixtures/gate-logs/kept.log')
        self.git('commit', '-qm', 'initial fixture')

    def git(self, *args):
        return subprocess.run(['git', '--git-dir='+str(self.gd), '--work-tree='+str(self.root), *args],
                              check=True, text=True, capture_output=True).stdout.strip()

    def test_admitted_tracked_log_survives_full_snapshot_with_narrow_exception(self):
        (self.root/'sup/tests/fixtures/runtime.log').write_text('runtime\n')
        (self.logs/'backup.bak.log').write_text('backup\n')
        (self.logs/'.env.log').write_text('configuration\n')
        self.fixture.write_text('new reviewed fixture\n')
        index.snapshot(self.root, self.gd, 'log source exception')
        tracked = self.git('ls-files').splitlines()
        self.assertIn('sup/tests/fixtures/gate-logs/kept.log', tracked)
        self.assertNotIn('sup/tests/fixtures/runtime.log', tracked)
        self.assertNotIn('sup/tests/fixtures/gate-logs/backup.bak.log', tracked)
        self.assertNotIn('sup/tests/fixtures/gate-logs/.env.log', tracked)
        self.assertEqual(self.git('show', 'HEAD:sup/tests/fixtures/gate-logs/kept.log'), 'new reviewed fixture')

    def test_admission_cannot_bypass_credential_scan(self):
        before = self.git('rev-parse', 'HEAD')
        self.fixture.write_text('ghp_'+'x'*36)
        with self.assertRaisesRegex(ValueError, 'credential scan refused'):
            index.snapshot(self.root, self.gd, 'must refuse credential')
        self.assertEqual(self.git('rev-parse', 'HEAD'), before)


if __name__ == '__main__':
    unittest.main()
