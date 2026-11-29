"""Integrity coverage for direct isolation policy helper sources."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import isolation_policy as policy


class IsolationPolicySourceInventory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='policy-helper-source-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / 'repo'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.repo / 'tracked').write_text('fixture\n')
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
        self.home = self.base / 'home'
        self.cli = self.home / '.npm-global/lib/node_modules/@openai/codex'
        self.cli.mkdir(parents=True)
        (self.home / '.codex').mkdir()
        (self.home / '.codex/auth.json').write_text('{}')
        (self.home / '.codex/config.toml').write_text('')
        (self.home / '.cache/baloot-gate-slots').mkdir(parents=True)
        self.source = self.base / 'sup'
        (self.source / 'isolate_parts').mkdir(parents=True)
        for path in (*SUP.glob('isola*.py'), *(SUP / 'isolate_parts').glob('*.py')):
            destination = self.source / path.relative_to(SUP)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        for name in ('executable_evidence.py', 'git_worktree_guard.py'):
            shutil.copy2(SUP / name, self.source / name)

    def configuration(self):
        with mock.patch.object(policy, '__file__', str(self.source / 'isolation_policy.py')), \
             mock.patch.object(Path, 'home', return_value=self.home):
            return policy.configuration(self.repo)

    def test_helper_sources_dict_has_exact_keys_and_digests(self):
        actual = self.configuration()['helper_sources']
        self.assertEqual(list(actual), ['executable_evidence.py', 'git_worktree_guard.py'])
        self.assertEqual(actual, {
            'executable_evidence.py': '3c0409ba4f87e39862864b9a3723cf123e71a3d9943d5efe91818898216130f8',
            'git_worktree_guard.py': '21ff2ce60bdcbd2ceabef07438468efea4901ec8918e91b1e3605de9705512ec',
        })

    def test_configuration_hashes_executable_evidence_bytes(self):
        self.assertEqual(self.configuration()['helper_sources']['executable_evidence.py'],
                         hashlib.sha256((self.source / 'executable_evidence.py').read_bytes()).hexdigest())

    def test_configuration_hashes_git_worktree_guard_bytes(self):
        self.assertEqual(self.configuration()['helper_sources']['git_worktree_guard.py'],
                         hashlib.sha256((self.source / 'git_worktree_guard.py').read_bytes()).hexdigest())

    def test_configuration_hashes_helper_bytes_after_capture(self):
        original = policy.bounded_leaf
        captured = {}

        def capture_then_change(path, limit, kind, directory_ok=False):
            value = original(path, limit, kind, directory_ok)
            if path.name == 'git_worktree_guard.py':
                captured['value'] = value
                path.write_bytes(b'changed after capture')
            return value

        with mock.patch.object(policy, 'bounded_leaf', side_effect=capture_then_change):
            actual = self.configuration()['helper_sources']['git_worktree_guard.py']
        self.assertEqual(actual, hashlib.sha256(captured['value']).hexdigest())
        self.assertNotEqual(actual, hashlib.sha256((self.source / 'git_worktree_guard.py').read_bytes()).hexdigest())

    def test_source_member_exact_limit_is_accepted(self):
        path = self.source / 'git_worktree_guard.py'
        path.write_bytes(b'x' * (1024 * 1024))
        result = policy.bounded_leaf(path, 1024 * 1024, 'policy source member')
        self.assertEqual(len(result), 1024 * 1024)

    def test_source_member_limit_plus_one_refuses(self):
        path = self.source / 'git_worktree_guard.py'
        path.write_bytes(b'x' * (1024 * 1024 + 1))
        with self.assertRaises(ValueError) as raised:
            policy.bounded_leaf(path, 1024 * 1024, 'policy source member')
        self.assertEqual(str(raised.exception), 'policy source member too large')

    def test_configuration_accepts_exact_cap_helper_and_hashes_it(self):
        path = self.source / 'git_worktree_guard.py'
        raw = b'x' * (1024 * 1024)
        path.write_bytes(raw)
        result = self.configuration()
        self.assertEqual(result['helper_sources']['git_worktree_guard.py'], hashlib.sha256(raw).hexdigest())

    def test_configuration_refuses_cap_plus_one_helper(self):
        path = self.source / 'git_worktree_guard.py'
        path.write_bytes(b'x' * (1024 * 1024 + 1))
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member too large')

    def test_configuration_refuses_cap_plus_one_executable_evidence(self):
        path = self.source / 'executable_evidence.py'
        path.write_bytes(b'x' * (1024 * 1024 + 1))
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member too large')

    def test_executable_evidence_symlink_refuses(self):
        path = self.source / 'executable_evidence.py'
        path.unlink()
        path.symlink_to(self.source / 'git_worktree_guard.py')
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member is a symlink')

    def test_helper_source_symlink_refuses(self):
        path = self.source / 'git_worktree_guard.py'
        path.unlink()
        path.symlink_to(self.source / 'executable_evidence.py')
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member is a symlink')

    def test_helper_source_dangling_symlink_refuses(self):
        path = self.source / 'git_worktree_guard.py'
        path.unlink()
        path.symlink_to(self.source / 'missing.py')
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member is a symlink')

    def test_helper_source_directory_refuses(self):
        path = self.source / 'git_worktree_guard.py'
        path.unlink()
        path.mkdir()
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member is not regular')

    def test_helper_source_fifo_refuses_before_timeout(self):
        path = self.source / 'git_worktree_guard.py'
        path.unlink()
        os.mkfifo(path)
        errors = []

        def configure():
            try:
                self.configuration()
            except Exception as exc:
                errors.append(exc)

        worker = threading.Thread(target=configure, daemon=True)
        worker.start()
        worker.join(timeout=1)
        self.assertFalse(worker.is_alive(), 'FIFO source read blocked')
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], ValueError)
        self.assertEqual(str(errors[0]), 'policy source member is not regular')

    def test_absent_helper_refuses(self):
        (self.source / 'git_worktree_guard.py').unlink()
        with self.assertRaises(ValueError) as raised:
            self.configuration()
        self.assertEqual(str(raised.exception), 'policy source member is not regular')

    def test_invalid_utf8_helper_bytes_are_hashed_raw(self):
        path = self.source / 'git_worktree_guard.py'
        path.write_bytes(b'\xff\x00')
        actual = self.configuration()['helper_sources']['git_worktree_guard.py']
        self.assertEqual(actual, hashlib.sha256(b'\xff\x00').hexdigest())
        path.write_bytes(b'valid utf8')
        self.assertEqual(self.configuration()['helper_sources']['git_worktree_guard.py'],
                         hashlib.sha256(b'valid utf8').hexdigest())


if __name__ == '__main__':
    unittest.main()
