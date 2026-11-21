"""Hosted-only metadata budgets preserve the real Git/config/registry guards."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import git_worktree_guard as guard
import isolation_policy
import pilot_git


class PilotMetadataBounds(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.env = pilot_git.environment()
        self.env.update(HOME=str(self.root), GIT_CONFIG_GLOBAL='/dev/null')
        subprocess.run(['/usr/bin/git', '-C', str(self.repo), 'init', '-q'],
                       env=self.env, check=True, capture_output=True)

    def raw(self, *args):
        return subprocess.run(['/usr/bin/git', '-C', str(self.repo), *args],
                              env=self.env, check=True, capture_output=True)

    def command(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            return pilot_git.command(['-C', str(self.repo), 'status'])

    def test_real_config_small_allowed_large_local_and_worktree_refused(self):
        argv = self.command()
        self.assertEqual(argv[-1], 'status')
        self.assertIn('core.fsmonitor=false', argv)
        config = self.repo / '.git/config'
        original = config.read_bytes()
        self.raw('config', 'user.name', 'x' * 2048)
        with mock.patch.object(guard, 'METADATA_BYTES', 1024):
            with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
                self.command()
        config.write_bytes(original)
        self.raw('config', 'extensions.worktreeConfig', 'true')
        worktree = self.repo / '.git/config.worktree'
        worktree.write_text('[user]\nname = ' + 'x' * 2048 + '\n')
        with mock.patch.object(guard, 'METADATA_BYTES', 1024):
            with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
                self.command()

    def test_actual_operator_config_large_identity_refused_small_identity_preserved(self):
        config = self.root / 'operator.gitconfig'
        config.write_text('[user]\nname = Fixture\nemail = fixture@example.invalid\n')
        with mock.patch.dict(os.environ, {'GIT_CONFIG_GLOBAL': str(config)}):
            values = pilot_git.operator_options()
            self.assertIn('user.name=Fixture', values)
            config.write_text('[user]\nname = ' + 'x' * 2048 + '\n')
            with mock.patch.object(guard, 'METADATA_BYTES', 1024):
                with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
                    pilot_git.operator_options()

    def test_metadata_stderr_overflow_and_stdout_limit_and_timeout_reap(self):
        children = []
        original = subprocess.Popen
        def launch(*args, **kwargs):
            child = original(*args, **kwargs)
            children.append(child)
            return child
        with mock.patch.object(guard.subprocess, 'Popen', side_effect=launch):
            with mock.patch.object(guard, 'METADATA_BYTES', 16), mock.patch.object(guard, 'REF_BYTES', 16):
                for fd, message in ((1, 'metadata exceeds'), (2, 'diagnostics exceed')):
                    with self.subTest(fd=fd), self.assertRaisesRegex(ValueError, message):
                        guard.run_metadata([sys.executable, '-c',
                                            f'import os,time;os.write({fd},b"x"*17);time.sleep(60)'],
                                           env=self.env, capture_output=True)
            with mock.patch.object(guard, 'INSPECTION_TIMEOUT', 0.1):
                with self.assertRaisesRegex(ValueError, 'timed out'):
                    guard.run_metadata([sys.executable, '-c', 'import time;time.sleep(60)'],
                                       env=self.env, capture_output=True)
        self.assertEqual(len(children), 3)
        for child in children:
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdout.closed)
            self.assertTrue(child.stderr.closed)

    def test_metadata_bytes_text_newlines_and_error_rc_preserved(self):
        script = 'import os;os.write(1,b"ok\\r\\n");os.write(2,b"error\\r");raise SystemExit(7)'
        binary = guard.run_metadata([sys.executable, '-c', script], env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((binary.returncode, binary.stdout, binary.stderr), (7, b'ok\r\n', b'error\r'))
        text = guard.run_metadata([sys.executable, '-c', script], env=self.env,
                                  capture_output=True, text=True)
        self.assertEqual((text.returncode, text.stdout, text.stderr), (7, 'ok\n', 'error\n'))

    def test_snapshot_actual_bytes_and_changes_symlink_fifo_and_oversize(self):
        config = self.repo / '.git/config'
        original = config.read_bytes()
        expected = isolation_policy.git_config_snapshot(self.repo)
        self.assertEqual(expected[str(config)], hashlib.sha256(original).hexdigest())
        config.write_bytes(original + b'\n')
        self.assertNotEqual(isolation_policy.git_config_snapshot(self.repo), expected)
        config.unlink()
        other = self.root / 'config'
        other.write_bytes(original)
        config.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            isolation_policy.git_config_snapshot(self.repo)
        config.unlink()
        os.mkfifo(config)
        with self.assertRaisesRegex(ValueError, 'not a regular file'):
            isolation_policy.git_config_snapshot(self.repo)
        config.unlink()
        config.write_bytes(b'x' * (guard.METADATA_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
            isolation_policy.git_config_snapshot(self.repo)

    def test_snapshot_gitdir_and_common_pointers_bounded_without_losing_resolution(self):
        metadata = self.repo / '.git'
        moved = self.root / 'metadata'
        metadata.rename(moved)
        metadata.write_text('gitdir: ../metadata\n')
        snapshot = isolation_policy.git_config_snapshot(self.repo)
        self.assertIn(str(moved / 'config'), snapshot)
        common = self.root / 'common'
        common.mkdir()
        (common / 'config').write_text('[core]\nfilemode = true\n')
        (moved / 'commondir').write_text('../common\n')
        self.assertIn(str(common / 'config'), isolation_policy.git_config_snapshot(self.repo))
        (moved / 'commondir').write_text('x' * (guard.REF_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
            isolation_policy.git_config_snapshot(self.repo)
        metadata.write_text('gitdir: ' + 'x' * (guard.REF_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'git marker too large'):
            isolation_policy.git_config_snapshot(self.repo)

    def test_registry_real_snapshot_match_mismatch_and_large_or_fifo_refuse(self):
        directory = self.root / 'guards'
        snapshot = isolation_policy.git_config_snapshot(self.repo)
        pilot_git.register_guard({'cwd': str(self.repo), 'git_config_snapshot': snapshot}, directory)
        target = next(directory.iterdir())
        with mock.patch.object(pilot_git, 'GUARDS', directory):
            pilot_git.check_guard(['-C', str(self.repo)])
            config = self.repo / '.git/config'
            original = config.read_bytes()
            config.write_bytes(original + b'\n')
            with self.assertRaisesRegex(ValueError, 'Git config changed'):
                pilot_git.check_guard(['-C', str(self.repo)])
            config.write_bytes(original)
            target.write_text(' ' * (guard.METADATA_BYTES + 1))
            with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
                pilot_git.check_guard(['-C', str(self.repo)])
            target.unlink()
            os.mkfifo(target)
            with self.assertRaisesRegex(ValueError, 'not a regular file'):
                pilot_git.check_guard(['-C', str(self.repo)])

    def test_exact_regular_file_cap_requires_eof(self):
        path = self.root / 'bytes'
        path.write_bytes(b'x' * 16)
        self.assertEqual(guard.read_metadata(path, 16), b'x' * 16)
        path.write_bytes(b'x' * 17)
        with self.assertRaisesRegex(ValueError, 'metadata exceeds'):
            guard.read_metadata(path, 16)


if __name__ == '__main__':
    unittest.main()
