"""Hosted-only regressions for the real index/HEAD guard and its stream reader."""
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
import pilot_git


class GitlinkInventoryStream(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        self.env = pilot_git.environment()
        self.env.update(HOME=str(self.repo), GIT_CONFIG_GLOBAL='/dev/null')
        self.git('init', '-q', '-b', 'main')

    def git(self, *args):
        return subprocess.run(['/usr/bin/git', '-C', str(self.repo),
                               '-c', 'core.hooksPath=/dev/null', *args],
                              env=self.env, check=True, capture_output=True).stdout

    def inspect(self):
        guard.refuse_gitlinks(['-C', str(self.repo)], pilot_git.SAFE, self.env, self.repo)

    def seed(self):
        (self.repo / 'file').write_text('fixture\n')
        self.git('add', 'file')
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def test_prefix_across_every_chunk_boundary_and_no_path_false_positive(self):
        data = b'100644 blob x\tpath160000 name\0' + b'160000 commit x\tsub\0'
        for chunk_size in range(1, len(data) + 1):
            with self.subTest(chunk_size=chunk_size):
                modes = guard._Modes()
                for offset in range(0, len(data), chunk_size):
                    modes.feed(data[offset:offset + chunk_size])
                    self.assertLessEqual(len(modes.prefix), 7)
                self.assertTrue(modes.found)
        modes = guard._Modes()
        modes.feed(b'100644 blob x\t160000 path\0')
        self.assertFalse(modes.found)
        modes.feed(b'160000 ')
        self.assertTrue(modes.found)  # Preserve the old final non-NUL row check.

    def test_oversized_record_and_inventory_retains_only_prefix(self):
        modes = guard._Modes()
        modes.feed(b'100644 ')
        for _ in range(160):
            modes.feed(b'x' * 65536)
            self.assertEqual(modes.prefix, b'100644 ')
        self.assertFalse(modes.found)
        modes.feed(b'\0' + b'160')
        modes.feed(b'000 commit x\tsub\0')
        self.assertTrue(modes.found)

    def test_real_pipe_large_stdout_and_stderr_do_not_truncate_inventory(self):
        script = ("import os\nfor _ in range(160):\n"
                  " os.write(1,b'100644 '+b'x'*65520+b'\\0')\n"
                  " os.write(2,b'e'*65536)\n"
                  "os.write(1,b'160');os.write(1,b'000 commit x\\tsub\\0')\n")
        rc, output, found = guard._inspect([sys.executable, '-c', script], self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(output, b'')
        self.assertTrue(found)

    def test_unborn_regular_index_and_head_then_both_gitlink_locations(self):
        self.inspect()  # A truly unborn branch remains supported.
        oid = self.seed()
        self.inspect()
        self.git('update-index', '--add', '--cacheinfo', '160000,' + oid + ',sub')
        with self.assertRaisesRegex(ValueError, '160000'):
            self.inspect()
        self.git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '-qm', 'gitlink')
        self.git('update-index', '--force-remove', 'sub')
        with self.assertRaisesRegex(ValueError, '160000'):
            self.inspect()  # HEAD still contains the gitlink, index does not.

    def test_corrupt_index_and_existing_broken_head_are_not_unborn(self):
        self.seed()
        index = self.repo / '.git/index'
        previous = index.read_bytes()
        index.write_bytes(b'broken-index')
        with self.assertRaisesRegex(ValueError, 'cannot inspect'):
            self.inspect()
        index.write_bytes(previous)
        (self.repo / '.git/refs/heads/main').write_text('f' * 40 + '\n')
        with self.assertRaisesRegex(ValueError, 'cannot inspect'):
            self.inspect()

    def test_ref_capture_exact_bound_overflow_and_nonzero_rc(self):
        with mock.patch.object(guard, 'REF_BYTES', 16):
            rc, output, found = guard._inspect(
                [sys.executable, '-c', "import os;os.write(1,b'x'*16)"], self.env, capture=True)
            self.assertEqual((rc, output, found), (0, b'x' * 16, False))
            with self.assertRaisesRegex(ValueError, 'exceeds inspection bound'):
                guard._inspect([sys.executable, '-c', "import os;os.write(1,b'x'*17)"],
                               self.env, capture=True)
        rc, _, _ = guard._inspect([sys.executable, '-c', 'raise SystemExit(23)'], self.env)
        self.assertEqual(rc, 23)

    def test_timeout_kills_reaps_and_keeps_scope_process_group(self):
        children = []
        original = subprocess.Popen
        def launch(*args, **kwargs):
            self.assertNotIn('start_new_session', kwargs)
            self.assertNotIn('process_group', kwargs)
            child = original(*args, **kwargs)
            children.append(child)
            return child
        with mock.patch.object(guard.subprocess, 'Popen', side_effect=launch):
            with mock.patch.object(guard, 'INSPECTION_TIMEOUT', 0.1):
                with self.assertRaisesRegex(ValueError, 'timed out'):
                    guard._inspect([sys.executable, '-c', 'import time;time.sleep(60)'], self.env)
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].returncode)
        self.assertTrue(children[0].stdout.closed)
        self.assertTrue(children[0].stderr.closed)
        _, group, _ = guard._inspect(
            [sys.executable, '-c', 'import os;print(os.getpgrp())'], self.env, capture=True)
        self.assertEqual(int(group), os.getpgrp())

    def test_no_repository_remains_a_no_process_guard(self):
        with mock.patch.object(guard.subprocess, 'Popen', side_effect=AssertionError('unexpected Git')):
            guard.refuse_gitlinks([], [], self.env, None)


if __name__ == '__main__':
    unittest.main()
