import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
ADMIN_PATH = ROOT / 'sup' / 'enforcement-admin.py'
OWNER_PATH = ROOT / 'sup'
sys.path.insert(0, str(OWNER_PATH))
SPEC = importlib.util.spec_from_file_location('enforcement_admin_under_test', ADMIN_PATH)
admin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(admin)


class EnforcementAdminAlertValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'repo'
        self.state = self.root / 'state'
        self.repo.mkdir()
        self.state.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.email', 'pilot@example.invalid')
        self.git('config', 'user.name', 'Pilot Test')
        (self.repo / 'tracked').write_text('fixture\n')
        self.git('add', 'tracked')
        self.git('commit', '-qm', 'fixture')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.main = self.git('rev-parse', 'origin/main').strip()
        self.alert = self.state / 'enforcement-outside-merges.json'
        self.alert.write_text('{"main":"' + self.main + '","commits":[]}\n')
        self.alert_bytes = self.alert.read_bytes()
        self.env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout

    def cli(self):
        return subprocess.run([sys.executable, str(ADMIN_PATH), 'ack-owner-merge',
                               '--state', str(self.state), '--repo', str(self.repo),
                               '--reason', 'owner merge #7 ledger:fixture', '--main', self.main],
                              env=self.env, capture_output=True, text=True)

    def invoke_cli_entry(self):
        with patch.object(sys, 'argv', [str(ADMIN_PATH), 'ack-owner-merge', '--state',
                    str(self.state), '--repo', str(self.repo), '--reason',
                    'owner merge #7 ledger:fixture', '--main', self.main]):
            return admin.main_cli()

    def test_durable_pair_precedes_alert_unlink(self):
        events = []
        original_fsync = os.fsync
        original_replace = Path.replace
        original_unlink = Path.unlink

        def fsync(fd):
            target = Path(os.readlink('/proc/self/fd/' + str(fd)))
            is_directory = target.is_dir()
            result = original_fsync(fd)
            if is_directory:
                events.append(('dir-fsync', target))
            else:
                events.append(('file-fsync', target.name))
            return result

        def replace(path, target):
            result = original_replace(path, target)
            events.append(('replace', Path(target).name))
            return result

        def unlink(path, *args, **kwargs):
            if path == self.alert:
                events.append(('alert-unlink', path.name))
            return original_unlink(path, *args, **kwargs)

        with patch.object(os, 'fsync', fsync), patch.object(Path, 'replace', replace), \
                patch.object(Path, 'unlink', unlink):
            self.assertEqual(self.invoke_cli_entry(), 0)

        for name in ('enforcement-observe-installed', 'merge-observed-main'):
            marker_replace = events.index(('replace', name))
            file_sync = max(i for i, event in enumerate(events[:marker_replace])
                            if event[0] == 'file-fsync' and event[1].startswith('.owner-'))
            directory_sync = next(i for i, event in enumerate(events[marker_replace + 1:],
                                    marker_replace + 1)
                                  if event == ('dir-fsync', self.state))
            self.assertLess(file_sync, marker_replace)
            self.assertGreater(directory_sync, marker_replace)
        unlink_index = events.index(('alert-unlink', self.alert.name))
        for name in ('enforcement-observe-installed', 'merge-observed-main'):
            replace_index = events.index(('replace', name))
            dir_index = next(i for i, event in enumerate(events[replace_index + 1:], replace_index + 1)
                             if event == ('dir-fsync', self.state))
            self.assertLess(dir_index, unlink_index)
        self.assertFalse(self.alert.exists())

    def test_second_marker_failure_keeps_alert_and_retry_finishes(self):
        original_replace = Path.replace

        def fail_second(path, target):
            if Path(target).name == 'merge-observed-main':
                raise OSError('injected merge-observed-main replace failure')
            return original_replace(path, target)

        stderr = StringIO()
        with patch.object(Path, 'replace', fail_second), redirect_stderr(stderr):
            self.assertEqual(self.invoke_cli_entry(), 1)
        self.assertEqual(stderr.getvalue(),
                         'supervisor lifecycle refused: injected merge-observed-main replace failure\n')
        self.assertEqual(self.alert.read_bytes(), self.alert_bytes)
        self.assertEqual((self.state / 'enforcement-observe-installed').read_text(), self.main + '\n')
        self.assertFalse((self.state / 'merge-observed-main').exists())

        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('enforcement-observe-installed', 'merge-observed-main'):
            self.assertEqual((self.state / name).read_bytes(), (self.main + '\n').encode())
        self.assertFalse(self.alert.exists())

    def test_symlinked_marker_refused(self):
        marker = self.state / 'merge-observed-main'
        marker.symlink_to(self.root / 'absent-target')
        result = self.cli()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, 'supervisor lifecycle refused: symlinked owner state\n')
        self.assertEqual(self.alert.read_bytes(), self.alert_bytes)

    def test_marker_modes_are_0600(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('enforcement-observe-installed', 'merge-observed-main'):
            self.assertEqual((self.state / name).stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
