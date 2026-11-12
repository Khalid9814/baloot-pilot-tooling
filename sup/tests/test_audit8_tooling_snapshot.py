"""Explicit tooling snapshots commit only the scanned index bytes."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('audit8_tooling', SUP / 'tooling-index.py')
index = importlib.util.module_from_spec(spec); spec.loader.exec_module(index)


class SnapshotBytes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.tree = self.root / 'tree'; self.tree.mkdir()
        self.gd = self.root / 'git'; subprocess.run(['git', 'init', '--bare', '-q', str(self.gd)], check=True)
        self.git('config', 'user.name', 'fixture'); self.git('config', 'user.email', 'fixture@local')
        self.git('config', 'commit.gpgsign', 'false')
        self.path = self.tree / 'source'; self.path.write_text('scanned source\n')

    def git(self, *args):
        return subprocess.run(['git', '--git-dir=' + str(self.gd), '--work-tree=' + str(self.tree), *args],
                              capture_output=True, text=True)

    def test_a7_23_replacement_between_scan_and_add_is_refused(self):
        original = index.secret_reason
        def scan(raw):
            reason = original(raw)
            if raw == b'scanned source\n': self.path.write_text('ghp_' + 'x' * 36)
            return reason
        with patch.object(index, 'secret_reason', side_effect=scan):
            with self.assertRaisesRegex(ValueError, 'staged credential'):
                index.snapshot(self.tree, self.gd, 'fixture', only=['source'])
        self.assertNotEqual(self.git('rev-parse', '--verify', 'HEAD').returncode, 0)

    def test_a7_23_commit_does_not_reread_replaced_worktree_bytes(self):
        original = subprocess.run
        def run(argv, **kwargs):
            if 'commit' in argv: self.path.write_text('ghp_' + 'x' * 36)
            return original(argv, **kwargs)
        with patch.object(index.subprocess, 'run', side_effect=run):
            index.snapshot(self.tree, self.gd, 'fixture', only=['source'])
        self.assertEqual(self.git('show', 'HEAD:source').stdout, 'scanned source\n')
