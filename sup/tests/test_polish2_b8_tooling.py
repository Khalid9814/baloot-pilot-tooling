"""G158: inventory sources must be regular files, including during replacement."""
import contextlib
import fcntl
import importlib.util
import io
import json
import multiprocessing
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('b8_index', SUP / 'tooling-index.py')
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)


class RegularSources(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root, self.gd = self.base / 'pilot', self.base / 'git'
        (self.root / 'sup').mkdir(parents=True)
        subprocess.run(['git', 'init', '--bare', '-q', str(self.gd)], check=True)
        for key, value in [('user.name', 'fixture'), ('user.email', 'fixture@local'),
                           ('commit.gpgsign', 'false')]:
            self.git('config', key, value)
        (self.gd / 'tooling-policy.json').write_text(json.dumps(dict(
            directories=['sup'], prune=[], deny=[], allow=['sup/**'])))
        self.source = self.root / 'sup/source.py'
        self.source.write_text('# admitted source\n')
        self.outside = self.base / 'outside.py'
        self.outside.write_text('# outside bytes must not be read\n')

    def git(self, *args, check=True):
        return subprocess.run(['git', '--git-dir=' + str(self.gd),
                               '--work-tree=' + str(self.root), *args],
                              check=check, capture_output=True, text=True)

    def snapshot(self, only=False):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return index.snapshot(self.root, self.gd, 'G158 fixture',
                                  only=['sup/source.py'] if only else None)

    def assert_no_commit(self):
        self.assertNotEqual(self.git('rev-parse', '--verify', 'HEAD', check=False).returncode, 0)

    def test_full_fifo_refuses_promptly_and_releases_snapshot_lock(self):
        self.source.unlink()
        os.mkfifo(self.source)
        # Real child with a bounded wait: a missing admission check blocks in read_bytes.
        try:
            result = subprocess.run([sys.executable, '-c',
                                     'import pathlib,runpy,sys; '
                                     'runpy.run_path(sys.argv[1])["snapshot"]('
                                     'pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[3]),'
                                     '"bounded FIFO probe")',
                                     str(index.__file__), str(self.root), str(self.gd)],
                                    capture_output=True, text=True, timeout=3)
        except subprocess.TimeoutExpired:
            self.fail('snapshot blocked on FIFO while holding tooling.lock')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('regular', result.stderr)
        self.assert_no_commit()
        with (self.gd / 'tooling.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.source.unlink()
        self.source.write_text('# next snapshot can proceed\n')
        self.snapshot()
        self.assertIn('next snapshot', self.git('show', 'HEAD:sup/source.py').stdout)

    def test_full_socket_is_refused_before_read(self):
        # Socket bind is denied by the author sandbox. Supply the OS metadata
        # at the admission seam; the FIFO test exercises a real special inode.
        original = Path.lstat
        info = self.source.lstat()
        socket_info = os.stat_result((stat.S_IFSOCK | 0o600, *info[1:]))

        def lstat(path, *args, **kwargs):
            return socket_info if path == self.source else original(path, *args, **kwargs)

        with patch.object(index.Path, 'lstat', lstat):
            with self.assertRaisesRegex(ValueError, 'regular'):
                self.snapshot()
        self.assert_no_commit()

    def test_replaced_inventory_inode_is_refused(self):
        original = subprocess.run
        replaced = False

        def run(argv, **kwargs):
            nonlocal replaced
            if 'ls-files' in argv and not replaced:
                replaced = True
                self.source.rename(self.base / 'saved.py')
                self.source.write_text('# different regular inode\n')
            return original(argv, **kwargs)

        with patch.object(index.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(ValueError, 'changed'):
                self.snapshot()
        self.assertTrue(replaced)
        self.assert_no_commit()

    def test_symlink_and_fifo_replacements_at_open_are_refused(self):
        for kind in ['symlink', 'fifo', 'regular']:
            for only in [False, True]:
                with self.subTest(kind=kind, only=only):
                    self.git('symbolic-ref', 'HEAD', f'refs/heads/{kind}-{only}')
                    self.git('read-tree', '--empty')
                    self.source.unlink()
                    self.source.write_text('# admitted source\n')
                    original = os.open
                    replaced = False

                    def open_source(path, flags, *args, **kwargs):
                        nonlocal replaced
                        if Path(path).name == self.source.name and not replaced:
                            replaced = True
                            if kind == 'fifo':
                                self.source.unlink()
                                os.mkfifo(self.source)
                            elif kind == 'symlink':
                                self.source.unlink()
                                self.source.symlink_to(self.outside)
                            else:
                                self.source.rename(self.base / f'saved-{only}.py')
                                self.source.write_text('# replacement regular inode\n')
                        return original(path, flags, *args, **kwargs)

                    with patch.object(index.os, 'open', side_effect=open_source):
                        with self.assertRaises(ValueError):
                            self.snapshot(only=only)
                    self.assertTrue(replaced)
                    self.assert_no_commit()

    def test_parent_symlink_replacement_is_refused(self):
        original = os.open
        outside = self.base / 'outside-dir'
        outside.mkdir()
        (outside / 'source.py').write_text('# outside parent\n')
        replaced = False

        def open_source(path, flags, *args, **kwargs):
            nonlocal replaced
            if Path(path) == self.root and not replaced:
                replaced = True
                (self.root / 'sup').rename(self.base / 'saved-sup')
                (self.root / 'sup').symlink_to(outside, target_is_directory=True)
            return original(path, flags, *args, **kwargs)

        with patch.object(index.os, 'open', side_effect=open_source):
            with self.assertRaises(ValueError):
                self.snapshot()
        self.assertTrue(replaced)
        self.assert_no_commit()

    def test_staged_symlink_is_refused_even_if_original_inode_is_restored(self):
        for only in [False, True]:
            with self.subTest(only=only):
                self.git('symbolic-ref', 'HEAD', f'refs/heads/staged-{only}')
                self.git('read-tree', '--empty')
                original = subprocess.run
                replaced = False

                def run(argv, **kwargs):
                    nonlocal replaced
                    if 'add' in argv and not replaced:
                        replaced = True
                        saved = self.base / 'saved.py'
                        self.source.rename(saved)
                        self.source.symlink_to(self.outside)
                        try:
                            return original(argv, **kwargs)
                        finally:
                            self.source.unlink()
                            saved.rename(self.source)
                    return original(argv, **kwargs)

                with patch.object(index.subprocess, 'run', side_effect=run):
                    with self.assertRaisesRegex(ValueError, 'regular'):
                        self.snapshot(only=only)
                self.assertTrue(replaced)
                self.assert_no_commit()

    def test_post_add_fifo_replacement_is_refused(self):
        original = subprocess.run

        def run(argv, **kwargs):
            result = original(argv, **kwargs)
            if 'add' in argv:
                self.source.unlink()
                os.mkfifo(self.source)
            return result

        with patch.object(index.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(ValueError, 'regular'):
                self.snapshot()
        self.assert_no_commit()

    def test_rejected_fifo_does_not_block_a_concurrent_explicit_snapshot(self):
        self.source.unlink()
        os.mkfifo(self.source)
        (self.root / 'sup/safe.py').write_text('# independently admitted source\n')
        ctx = multiprocessing.get_context('fork')
        ready, release, contender = ctx.Event(), ctx.Event(), ctx.Event()

        def full_snapshot():
            original = Path.lstat

            def lstat(path, *args, **kwargs):
                if path == self.source:
                    ready.set()
                    if not release.wait(5):
                        raise AssertionError('test rendezvous timed out')
                return original(path, *args, **kwargs)

            with patch.object(index.Path, 'lstat', lstat):
                try:
                    self.snapshot()
                except ValueError:
                    return
                raise AssertionError('special inventory entry was admitted')

        def explicit_snapshot():
            contender.set()
            with contextlib.redirect_stdout(io.StringIO()):
                index.snapshot(self.root, self.gd, 'concurrent explicit fixture',
                               only=['sup/safe.py'])

        first = ctx.Process(target=full_snapshot)
        second = ctx.Process(target=explicit_snapshot)
        try:
            first.start()
            self.assertTrue(ready.wait(5), 'full snapshot did not reach admission')
            second.start()
            self.assertTrue(contender.wait(5), 'explicit snapshot did not start')
            release.set()
            first.join(5)
            second.join(5)
            self.assertEqual(first.exitcode, 0, 'full snapshot blocked/refusal failed')
            self.assertEqual(second.exitcode, 0, 'contender blocked behind FIFO snapshot')
        finally:
            release.set()
            for process in [first, second]:
                if process.pid is not None:
                    if process.is_alive():
                        process.terminate()
                    process.join(5)
        self.assertEqual(self.git('ls-tree', '--name-only', '-r', 'HEAD').stdout, 'sup/safe.py\n')


if __name__ == '__main__':
    unittest.main()
