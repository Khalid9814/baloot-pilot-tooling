"""No-follow and size bounds for isolation policy inputs."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import isolation_policy as policy


class IsolationPolicyInputBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='isolation-input-bounds-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_bounded_leaf_regular_exact_limit_and_absent(self):
        path = self.root / 'leaf'
        self.assertIsNone(policy.bounded_leaf(path, 4, 'test member'))
        path.write_bytes(b'abcd')
        self.assertEqual(policy.bounded_leaf(path, 4, 'test member'), b'abcd')
        path.write_bytes(b'abcde')
        with self.assertRaisesRegex(ValueError, 'test member too large'):
            policy.bounded_leaf(path, 4, 'test member')

    def test_bounded_leaf_symlink_fifo_and_directory_refusals(self):
        target = self.root / 'target'
        target.write_bytes(b'ok')
        link = self.root / 'link'
        link.symlink_to(target)
        with self.assertRaisesRegex(ValueError, 'git marker is a symlink'):
            policy.bounded_leaf(link, 8, 'git marker')
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, 'policy source member is not regular'):
            policy.bounded_leaf(fifo, 8, 'policy source member')
        directory = self.root / 'directory'
        directory.mkdir()
        with self.assertRaisesRegex(ValueError, 'policy source member is not regular'):
            policy.bounded_leaf(directory, 8, 'policy source member')
        self.assertIsNone(policy.bounded_leaf(directory, 8, 'git marker', directory_ok=True))

    def _configuration_fixture(self):
        base = self.root / f'fixture-{len(list(self.root.glob("fixture-*")))}'
        workspace = base / 'workspace'
        repo = workspace / 'repo'
        repo.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        (repo / 'tracked').write_text('fixture\n')
        subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
        home = base / 'home'
        cli = home / '.npm-global/lib/node_modules/@openai/codex'
        cli.mkdir(parents=True)
        (home / '.codex').mkdir()
        (home / '.codex/auth.json').write_text('{}')
        (home / '.codex/config.toml').write_text('')
        (home / '.cache/baloot-gate-slots').mkdir(parents=True)
        source = base / 'sup'
        (source / 'isolate_parts').mkdir(parents=True)
        for path in (*SUP.glob('isola*.py'), *(SUP / 'isolate_parts').glob('*.py')):
            destination = source / path.relative_to(SUP)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        for name in ('executable_evidence.py', 'git_worktree_guard.py'):
            shutil.copy2(SUP / name, source / name)
        return repo, home, source

    def _configuration(self, repo, home, source):
        with mock.patch.object(policy, '__file__', str(source / 'isolation_policy.py')), \
             mock.patch.object(Path, 'home', return_value=home):
            return policy.configuration(repo)

    def test_configuration_source_inventory_preserves_keys_and_digests(self):
        repo, home, source = self._configuration_fixture()
        config = self._configuration(repo, home, source)
        expected = {}
        members = sorted((*source.glob('isola*.py'), *(source / 'isolate_parts').glob('*.py')),
                         key=lambda p: str(p))
        for path in members:
            key = path.name if path.parent == source else str(path.relative_to(source))
            expected[key] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(config['sources'], expected)
        self.assertIn('isolation_audit.py', config['sources'])

    def test_source_inventory_rejects_symlink_fifo_directory_and_member_limit(self):
        for kind, expected in [('symlink', 'policy source member is a symlink'),
                               ('fifo', 'policy source member is not regular'),
                               ('directory', 'policy source member is not regular')]:
            with self.subTest(kind=kind):
                repo, home, source = self._configuration_fixture()
                member = source / 'isola-extra.py'
                if kind == 'symlink':
                    member.symlink_to(source / 'isolation_policy.py')
                elif kind == 'fifo':
                    os.mkfifo(member)
                else:
                    member.mkdir()
                with self.assertRaisesRegex(ValueError, expected):
                    self._configuration(repo, home, source)
        repo, home, source = self._configuration_fixture()
        (source / 'isola-extra.py').write_bytes(b'x' * (1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, 'policy source member too large'):
            self._configuration(repo, home, source)

    def test_source_inventory_aggregate_and_count_bounds(self):
        repo, home, source = self._configuration_fixture()
        for index in range(5):
            (source / f'isola-extra-{index}.py').write_bytes(b'x' * (900 * 1024))
        with self.assertRaisesRegex(ValueError, 'policy source aggregate too large'):
            self._configuration(repo, home, source)
        repo, home, source = self._configuration_fixture()
        for index in range(257 - len(list(source.glob('isola*.py')))):
            (source / f'isola-extra-{index:03}.py').write_bytes(b'x')
        with self.assertRaisesRegex(ValueError, 'policy source member count exceeded'):
            self._configuration(repo, home, source)

    def test_source_inventory_rejects_member_disappearing_after_glob(self):
        repo, home, source = self._configuration_fixture()
        vanished = source / 'isola-vanished.py'
        original_glob = Path.glob

        def glob_with_vanished(path, pattern):
            result = list(original_glob(path, pattern))
            if path == source and pattern == 'isola*.py':
                result.append(vanished)
            return result

        with mock.patch.object(Path, 'glob', autospec=True, side_effect=glob_with_vanished), \
             self.assertRaisesRegex(ValueError, 'policy source member is not regular'):
            self._configuration(repo, home, source)

    def test_configuration_rejects_oversized_and_fifo_git_markers_before_snapshot(self):
        from git_worktree_guard import REF_BYTES

        for kind in ('oversized', 'fifo'):
            with self.subTest(kind=kind):
                repo, home, source = self._configuration_fixture()
                marker = repo / '.git'
                shutil.rmtree(marker)
                if kind == 'oversized':
                    marker.write_bytes(b'x' * (REF_BYTES + 1))
                    expected = 'git marker too large'
                else:
                    os.mkfifo(marker)
                    # O_NONBLOCK makes opening a FIFO read-only safe even without a writer.
                    fd = os.open(marker, os.O_RDWR | os.O_NONBLOCK)
                    self.addCleanup(os.close, fd)
                    expected = 'git marker is not regular'
                with mock.patch.object(policy, 'git_config_snapshot',
                                       side_effect=AssertionError('snapshot ran first')) as snapshot:
                    with self.assertRaisesRegex(ValueError, expected):
                        self._configuration(repo, home, source)
                    snapshot.assert_not_called()

    def test_git_marker_symlink_fifo_and_exact_limit_bounds(self):
        repo = self.root / 'repo'
        repo.mkdir()
        external = self.root / 'external'
        external.write_text('gitdir: nowhere\n')
        (repo / '.git').symlink_to(external)
        with self.assertRaisesRegex(ValueError, 'git marker is a symlink'):
            policy.git_config_snapshot(repo)
        (repo / '.git').unlink()
        os.mkfifo(repo / '.git')
        with self.assertRaisesRegex(ValueError, 'git marker is not regular'):
            policy.git_config_snapshot(repo)
        (repo / '.git').unlink()
        from git_worktree_guard import REF_BYTES
        (repo / '.git').write_bytes(b'x' * (REF_BYTES + 1))
        with self.assertRaisesRegex(ValueError, 'git marker too large'):
            policy.git_config_snapshot(repo)
        (self.root / 'metadata').mkdir()
        (repo / '.git').write_bytes(b'gitdir: ../metadata' + b' ' * (REF_BYTES - len('gitdir: ../metadata')))
        self.assertEqual(set(policy.git_config_snapshot(repo).values()), {None})

    def test_real_cli_records_marker_refusal(self):
        workspace = self.root / 'W'
        repo = workspace / 'repo'
        repo.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        (repo / 'tracked').write_text('fixture\n')
        subprocess.run(['git', '-C', str(repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c',
                        'user.email=fixture@example.invalid', 'commit', '-qm', 'fixture'], check=True)
        marker = self.root / 'external-marker'
        marker.write_text('gitdir: ../gitdir\n')
        (repo / '.git').rename(repo / '.git.real')
        (repo / '.git').symlink_to(marker)
        home = self.root / 'cli-home'
        (home / '.npm-global/lib/node_modules/@openai/codex').mkdir(parents=True)
        (home / '.codex').mkdir()
        (home / '.codex/auth.json').write_text('{}')
        (home / '.codex/config.toml').write_text('')
        (home / '.cache/baloot-gate-slots').mkdir(parents=True)
        state = self.root / 'state'
        state.mkdir()
        (state / 'isolation-mode').write_text('enforce')
        output = self.root / 'OUT'
        env = dict(os.environ, HOME=str(home), PILOT_ISOLATION_STATE=str(state),
                   PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run(
            [sys.executable, '-B', str(SUP / 'isolate.py'), '--prove',
             '--flow', 'prep-implementation', '--workspace', str(workspace), '--docs', '--',
             'codex', 'exec', '-s', 'workspace-write', '-C', str(repo), '-o', str(output), '-'],
            env=env, cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        escalation = next(state.glob('ESCALATE-isolation-*'))
        self.assertIn('git marker is a symlink', escalation.read_text())
        receipt = next((state / 'isolation').glob('*/receipt.json'))
        self.assertIn('git marker is a symlink', receipt.read_text())

    def test_surface_operation_and_mount_key_golden(self):
        operations = []
        class Recorder:
            def __init__(self, value): self.value = str(value)
            def __truediv__(self, value): return Recorder(self.value + '/' + str(value))
            @property
            def parents(self): return [Recorder('/'), Recorder('/task')]
            def __str__(self): return self.value
            def is_file(self): operations.append('is_file'); return False
            def is_symlink(self): operations.append('is_symlink'); return False
            def is_dir(self): operations.append('is_dir'); return False
            def exists(self): operations.append('exists'); return False
        config = dict(ro=[], login=[], runtime_mounts=[], extra_mounts=[], cwd='/task',
                      home='/home/u', codex_home='/run/private', profile='task',
                      dependency_trees=[], private_dependencies=[], database_capability={})
        result = policy.surface(config, path_factory=Recorder)
        self.assertEqual(operations, ['is_file', 'is_dir', 'exists', 'exists', 'exists', 'exists'])
        self.assertEqual(set(result), {'mounts', 'skeleton_dirs'})
        self.assertEqual({(mount['kind'], mount['target']) for mount in result['mounts']}, {
            ('proc', '/proc'), ('dev', '/dev'), ('tmpfs', '/tmp'), ('tmpfs', '/run'),
            ('dir', '/etc'), ('dir', '/home/u'), ('dir', '/run/private'),
            ('bind', '/task'), ('ro-bind', '/run/egress.sock'),
            ('ro-bind', '/run/iso-agent-start'), ('bind', '/run/result')})

    def test_surface_git_pointer_operation_and_mount_key_golden(self):
        operations = []
        class Recorder:
            def __init__(self, value): self.value = str(value)
            def __truediv__(self, value): return Recorder(self.value + '/' + str(value))
            @property
            def parent(self): return Recorder(str(Path(self.value).parent))
            @property
            def parents(self): return [Recorder('/'), Recorder('/task')]
            def __str__(self): return self.value
            def is_file(self):
                operations.append('is_file')
                return self.value == '/task/.git'
            def is_symlink(self): operations.append('is_symlink'); return False
            def read_text(self): operations.append('read_text'); return 'gitdir: ../gitdir\n'
            def resolve(self, strict=False): operations.append('resolve'); return Recorder('/gitdir')
            def is_dir(self):
                operations.append('is_dir')
                return self.value == '/gitdir'
            def exists(self): operations.append('exists'); return False
        config = dict(ro=[], login=[], runtime_mounts=[], extra_mounts=[], cwd='/task',
                      home='/home/u', codex_home='/run/private', profile='task',
                      dependency_trees=[], private_dependencies=[], database_capability={})
        result = policy.surface(config, path_factory=Recorder)
        self.assertEqual(operations, [
            'is_file', 'is_symlink', 'read_text', 'resolve', 'is_dir', 'is_symlink',
            'exists', 'exists', 'exists', 'exists', 'exists', 'exists', 'exists', 'exists'])
        self.assertEqual(set(result), {'mounts', 'skeleton_dirs'})
        self.assertEqual({key for mount in result['mounts'] for key in mount},
                         {'kind', 'source', 'target'})
        self.assertEqual({(mount['kind'], mount['source'], mount['target'])
                          for mount in result['mounts'] if 'source' in mount}, {
            ('bind', '/task', '/task'),
            ('ro-bind', '/task/.git', '/task/.git'),
            ('bind', '/gitdir', '/gitdir'),
            ('ro-bind', '{socket}', '/run/egress.sock'),
            ('ro-bind', '{marker}', '/run/iso-agent-start'),
            ('bind', '{answer}', '/run/result')})


if __name__ == '__main__':
    unittest.main()
