import contextlib
import io
import os
from pathlib import Path
import subprocess
import stat
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import merge_enforcement
import pr_lifecycle


class MarkerPublicationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.remote = self.root / 'remote.git'
        self.repo = self.root / 'repo'
        self.state = self.root / 'state'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.call_log = self.root / 'gh-calls'
        gh = self.bin / 'gh'
        gh.write_text('#!/bin/sh\nprintf "[]\\n"\nprintf "%s\\n" "$*" >> "$GH_TEST_LOG"\n')
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'],
                        GH_TEST_LOG=str(self.call_log), BALOOT_HOST='khalidWorks',
                        BALOOT2_SHADOW='0', GIT_CONFIG_NOSYSTEM='1')
        self.git('init', '--bare', str(self.remote))
        self.git('clone', str(self.remote), str(self.repo))
        self.git('-C', str(self.repo), 'config', 'user.email', 'test@example.invalid')
        self.git('-C', str(self.repo), 'config', 'user.name', 'Test')
        (self.repo / 'tracked').write_text('first\n')
        self.git('-C', str(self.repo), 'add', 'tracked')
        self.git('-C', str(self.repo), 'commit', '-m', 'first')
        self.git('-C', str(self.repo), 'branch', '-M', 'main')
        self.git('-C', str(self.repo), 'push', '-u', 'origin', 'main')
        self.git('-C', str(self.repo), 'symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/remotes/origin/main')

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], check=True, capture_output=True, text=True, env=self.env)

    def cli(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, self.env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = merge_enforcement.main(['observe', '--repo', str(self.repo), '--state', str(self.state),
                                         '--plan', str(self.root / 'missing-plan.json')])
        return rc, out.getvalue(), err.getvalue()

    def advance_main(self):
        (self.repo / 'tracked').write_text('second\n')
        self.git('-C', str(self.repo), 'commit', '-am', 'second')
        self.git('-C', str(self.repo), 'push', 'origin', 'main')

    def inject(self, boundary, message):
        original_replace = pr_lifecycle.os.replace
        original_fsync = pr_lifecycle.os.fsync
        original_fdopen = pr_lifecycle.os.fdopen
        def failing_replace(src, dst):
            if Path(dst).name == 'merge-observed-main':
                raise OSError(message)
            return original_replace(src, dst)
        def failing_fsync(fd):
            if boundary == 'fsync':
                try:
                    path = Path(os.readlink(f'/proc/self/fd/{fd}'))
                    mode = os.fstat(fd).st_mode
                    if (path.parent == self.state and path.name.startswith('.merge-observed-main')
                            and stat.S_ISREG(mode)):
                        raise OSError(message)
                except OSError as exc:
                    if str(exc) == message:
                        raise
            return original_fsync(fd)
        def failing_fdopen(fd, *args, **kwargs):
            stream = original_fdopen(fd, *args, **kwargs)
            if boundary == 'write':
                class Broken:
                    def __enter__(self): return self
                    def __exit__(self, *exc): stream.close()
                    def write(self, value): raise OSError(message)
                    def flush(self): return stream.flush()
                return Broken()
            return stream
        if boundary == 'replace': return patch.object(pr_lifecycle.os, 'replace', side_effect=failing_replace)
        if boundary == 'fsync': return patch.object(pr_lifecycle.os, 'fsync', side_effect=failing_fsync)
        return patch.object(pr_lifecycle.os, 'fdopen', side_effect=failing_fdopen)

    def assert_refused(self, boundary):
        self.state.mkdir(parents=True, exist_ok=True)
        (self.state / 'enforcement-observe-installed').write_text('installed\n')
        old = self.git('-C', str(self.repo), 'rev-parse', 'origin/main').stdout.strip()
        marker = self.state / 'merge-observed-main'
        marker.write_text(old + '\n')
        self.advance_main()
        message = 'injected ' + boundary
        with self.inject(boundary, message):
            rc, _, err = self.cli()
        self.assertEqual(rc, 1)
        self.assertIn('enforcement refused: ' + message, err)
        self.assertEqual(marker.read_text(), old + '\n')
        self.assertEqual(len(marker.read_text().strip()), 40)
        rc, _, err = self.cli()
        self.assertEqual(rc, 0, err)
        self.assertNotIn('enforcement refused:', err)
        expected = self.git('-C', str(self.repo), 'rev-parse', 'origin/main').stdout.strip()
        self.assertEqual(marker.read_bytes(), (expected + '\n').encode())

    def test_MUTATION_OBSERVE_INITIAL_DIRECT_WRITE(self):
        message = 'injected initial write'
        with self.inject('write', message):
            rc, _, err = self.cli()
        marker = self.state / 'merge-observed-main'
        self.assertEqual(rc, 1)
        self.assertIn('enforcement refused: ' + message, err)
        self.assertFalse(marker.exists())
        rc, _, err = self.cli()
        self.assertEqual(rc, 0, err)
        self.assertNotIn('enforcement refused:', err)
        expected = self.git('-C', str(self.repo), 'rev-parse', 'origin/main').stdout.strip()
        self.assertEqual(marker.read_bytes(), (expected + '\n').encode())

    def test_MUTATION_OBSERVE_FINAL_DIRECT_WRITE(self):
        self.assert_refused('replace')

    def test_marker_file_fsync_failure_refuses_and_recovers(self):
        self.assert_refused('fsync')

    def test_marker_publication_is_durable_at_both_call_sites(self):
        self.state.mkdir(parents=True, exist_ok=True)
        events = []
        original_replace = pr_lifecycle.os.replace
        original_fsync = pr_lifecycle.os.fsync
        marker = self.state / 'merge-observed-main'

        def traced_fsync(fd):
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            mode = os.fstat(fd).st_mode
            if path.parent == self.state and path.name.startswith('.merge-observed-main') and stat.S_ISREG(mode):
                events.append(('file_fsync', path))
            elif path == self.state and stat.S_ISDIR(mode):
                events.append(('directory_fsync', path))
            return original_fsync(fd)

        def traced_replace(src, dst):
            if Path(dst) == marker:
                events.append(('replace', (Path(src), Path(dst))))
            return original_replace(src, dst)

        with patch.object(pr_lifecycle.os, 'replace', side_effect=traced_replace), \
             patch.object(pr_lifecycle.os, 'fsync', side_effect=traced_fsync):
            rc, _, err = self.cli()
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(events), 6)
        for offset in (0, 3):
            self.assertEqual([kind for kind, _ in events[offset:offset + 3]],
                             ['file_fsync', 'replace', 'directory_fsync'])
            _, temp_path = events[offset]
            _, (replace_src, replace_dst) = events[offset + 1]
            _, directory_path = events[offset + 2]
            self.assertEqual(temp_path, replace_src)
            self.assertEqual(replace_dst, marker)
            self.assertEqual(directory_path, self.state)

    def test_MUTATION_OBSERVE_NOT_DURABLE(self):
        self.test_marker_publication_is_durable_at_both_call_sites()

    def test_MUTATION_OBSERVE_NOT_TEXT(self):
        self.state.mkdir(parents=True, exist_ok=True)
        self.cli()
        marker = self.state / 'merge-observed-main'
        expected = self.git('-C', str(self.repo), 'rev-parse', 'origin/main').stdout.strip()
        self.assertEqual(marker.read_bytes(), (expected + '\n').encode())
        self.assertEqual(len(expected), 40)


if __name__ == '__main__':
    unittest.main()
