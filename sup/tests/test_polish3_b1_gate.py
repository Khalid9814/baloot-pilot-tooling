"""Gate inputs: exercise real Git index and bytes without launching heavy lanes."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(os.environ.get('PILOT_TEST_TOOLS_ROOT', '/home/khalid/work/codex-tasks')) / 'devtools'
sys.path.insert(0, str(TOOLS))
SPEC = importlib.util.spec_from_file_location('polish3_b1_gate', os.environ.get('POLISH3_B1_GATE', str(TOOLS/'gate.py')))
g = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = g
SPEC.loader.exec_module(g)


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.repo.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo/'package.json').write_text('{"scripts":{}}\n')
        (self.repo/'source.mjs').write_text('export const valid = true;\n')
        (self.repo/'with\ttab\nand-newline.mjs').write_text('export const valid = true;\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.repo, text=True).strip()

    def test_G028_skip_worktree_and_assume_unchanged_cannot_certify_other_bytes(self):
        for flag in ('skip-worktree', 'assume-unchanged'):
            with self.subTest(flag=flag):
                self.git('update-index', '--'+flag, 'source.mjs')
                (self.repo/'source.mjs').write_text('export const valid = false;\n')
                with self.assertRaises(ValueError):
                    g.input_identity(self.repo)
                self.git('update-index', '--no-'+flag, 'source.mjs')
                self.git('checkout', '--', 'source.mjs')

    def test_G028_clean_index_flags_also_refuse_and_ordinary_tree_still_passes(self):
        expected = g.input_identity(self.repo)
        self.git('update-index', '--skip-worktree', 'source.mjs')
        with self.assertRaises(ValueError):
            g.input_identity(self.repo)
        self.git('update-index', '--no-skip-worktree', 'source.mjs')
        self.assertEqual(g.input_identity(self.repo), expected)

    def test_G028_modified_bytes_behind_clean_stat_cache_and_filemode_are_rejected(self):
        source = self.repo/'source.mjs'
        original = source.stat()
        self.git('config', 'core.ignoreStat', 'true')
        self.git('config', 'core.trustctime', 'false')
        self.git('update-index', '--really-refresh')
        source.write_text('export const valid = null;\n')  # same length
        os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
        with self.assertRaises(ValueError):
            g.input_identity(self.repo)
        self.git('update-index', '--no-assume-unchanged', 'source.mjs')
        self.git('config', 'core.ignoreStat', 'false')
        self.git('checkout', '--', 'source.mjs')
        self.git('config', 'core.fileMode', 'false')
        source.chmod(0o755)
        with self.assertRaises(ValueError):
            g.input_identity(self.repo)

    def test_G028_gate_rejects_hidden_bytes_before_discovery_or_cache(self):
        self.git('update-index', '--skip-worktree', 'source.mjs')
        (self.repo/'source.mjs').write_text('changed\n')
        with patch.object(g, 'package_manifests', return_value=[]) as discovery, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(g.main([str(self.repo)]), 2)
            discovery.assert_not_called()

    def test_G028_raw_hash_detects_changed_bytes_despite_clean_git_status(self):
        source = self.repo/'source.mjs'
        self.git('config', 'core.trustctime', 'false')
        self.git('config', 'core.checkStat', 'minimal')
        os.utime(source, (1000000000, 1000000000))
        self.git('update-index', '--refresh')
        source.write_text('export const valid = null;\n')
        os.utime(source, (1000000000, 1000000000))
        self.assertEqual(self.git('status', '--porcelain'), '')
        with self.assertRaisesRegex(ValueError, 'bytes differ'):
            g.input_identity(self.repo)

    def test_G028_symlinks_and_executable_files_are_compared_as_their_git_objects(self):
        (self.repo/'link').symlink_to('source.mjs')
        (self.repo/'run.sh').write_text('#!/bin/sh\nexit 0\n')
        (self.repo/'run.sh').chmod(0o755)
        self.git('add', '.')
        self.git('commit', '-qm', 'symlink and executable')
        g.input_identity(self.repo)
        (self.repo/'link').unlink()
        (self.repo/'link').symlink_to('package.json')
        with self.assertRaises(ValueError):
            g.input_identity(self.repo)


if __name__ == '__main__':
    unittest.main()
