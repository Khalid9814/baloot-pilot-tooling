import os
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from code_generation import RUNTIME_DIRS, RUNTIME_FILES, pilot_runtime_member


IGNORE = (ROOT / '.gitignore').read_bytes()


class GitignoreRuntimeMembersTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'repo'
        self.root.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith('GIT_')}
        self.env.update({
            'GIT_CONFIG_GLOBAL': '/dev/null',
            'GIT_CONFIG_SYSTEM': '/dev/null',
            'GIT_CONFIG_NOSYSTEM': '1',
            'HOME': str(self.root),
        })
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.root / '.gitignore').write_bytes(IGNORE)

    def tearDown(self):
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, env=self.env,
                              check=True, capture_output=True, text=True).stdout

    def put(self, path):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('fixture\n')

    def ignored(self, paths):
        for path in paths:
            with self.subTest(path=path):
                result = subprocess.run(['git', 'check-ignore', '--no-index', '-q', '--', path],
                                        cwd=self.root, env=self.env)
                self.assertEqual(result.returncode, 0, f'Git did not ignore {path}')

    def candidate_members(self, root, *, git_free=False):
        probe = subprocess.run(['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
                               env=self.env, capture_output=True, text=True)
        if not git_free and probe.returncode == 0 and Path(probe.stdout.strip()).resolve() == root.resolve():
            result = subprocess.run(['git', '-C', str(root), 'ls-files', '-z'],
                                    env=self.env, check=True, capture_output=True)
            return {os.fsdecode(name) for name in result.stdout.split(b'\0') if name}

        members = set()
        for directory, dirnames, filenames in os.walk(root):
            dirnames[:] = [name for name in dirnames if name != '.git']
            parent = Path(directory)
            for name in filenames:
                path = parent / name
                member = path.relative_to(root).as_posix()
                if not pilot_runtime_member(member):
                    members.add(member)
        return members

    def test_every_runtime_classifier_path_class_is_ignored(self):
        paths = list(RUNTIME_FILES)
        paths.extend(f'{directory}/nested/state.json' for directory in RUNTIME_DIRS)
        paths.extend([
            'sup/pkg/worker.lock', 'sup/pkg/worker.lock.1', 'sup/pkg/worker.gate.lock.extra',
            'sup/pkg/worker.rlock', 'sup/pkg/worker.mutex', 'sup/pkg/worker.tmp',
            'sup/pkg/worker.tmp.1', 'sup/pkg/.lesson-note', 'sup/pkg/.standing-lessons.md',
            'autoreview/done/item', 'autoreview/logs/item', 'autoreview/fullcheck/item',
            'autoreview/attempts/item', 'autoreview/failed/item', 'autoreview/autoreview.log',
            'autoreview/cloud/dispatch.log', 'sup/pkg/__pycache__/module.cpython-312.pyc',
            'sup/pkg/module.pyc',
        ])
        self.assertTrue(all(pilot_runtime_member(path) for path in paths if not path.endswith('.pyc') and '__pycache__' not in path))
        for path in paths:
            self.put(path)
        self.ignored(paths)

    def test_new_sup_source_package_is_visible_with_shared_sup_exclude(self):
        info = self.root / '.git' / 'info' / 'exclude'
        info.write_text('sup/\n')
        paths = ['sup/fresh_pkg/__init__.py', 'sup/fresh_pkg/worker.py',
                 'sup/fresh_pkg/extraction.json']
        for path in paths:
            self.put(path)
        for path in paths:
            result = subprocess.run(['git', 'check-ignore', '--no-index', '-q', '--', path],
                                    cwd=self.root, env=self.env)
            self.assertNotEqual(result.returncode, 0, path)
        inventory = set(self.git('ls-files', '--others', '--exclude-standard').splitlines())
        self.assertTrue(set(paths).issubset(inventory))

    def test_runtime_sensitive_and_junk_files_stay_ignored_in_new_package(self):
        (self.root / '.git' / 'info' / 'exclude').write_text('sup/\n')
        base = 'sup/fresh_pkg/'
        paths = [base + name for name in (
            '.env', '.env.local', 'debug.log', 'saved.bak', 'worker.lock', 'worker.rlock',
            'worker.mutex', 'worker.tmp', 'worker.tmp.1', '.lesson-note',
            '.standing-lessons.md', '.gate.lock', '.gate.lock.2', 'worker.lock.1')]
        for path in paths:
            self.put(path)
        self.ignored(paths)
        inventory = set(self.git('ls-files', '--others', '--exclude-standard').splitlines())
        self.assertTrue(set(paths).isdisjoint(inventory))

    def test_fixture_junk_stays_ignored_and_logs_stay_visible(self):
        base = 'sup/tests/fixtures/q/'
        paths = [base + name for name in (
            '.env', '.env.local', 'x.lock', '.gate.lock', '.lesson-a', 'x.tmp', 'x.bak')]
        for path in paths:
            self.put(path)
        self.ignored(paths)
        visible = base + 'a.log'
        self.put(visible)
        result = subprocess.run(['git', 'check-ignore', '--no-index', '-q', '--', visible],
                                cwd=self.root, env=self.env)
        self.assertNotEqual(result.returncode, 0, visible)
        inventory = set(self.git('ls-files', '--others', '--exclude-standard').splitlines())
        self.assertTrue(set(paths).isdisjoint(inventory))
        self.assertIn(visible, inventory)

    def test_real_checkout_has_no_tracked_ignored_files(self):
        members = self.candidate_members(ROOT)
        members.update({'.gitignore', 'sup/.gitignore'})
        for member in sorted(members):
            source = ROOT / member
            self.assertTrue(source.is_file(), f'missing candidate member: {member}')
            target = self.root / member
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)

        self.git('add', '-f', '--', *sorted(members))
        self.assertEqual(self.git('ls-files', '-ci', '--exclude-standard'), '')

    def test_assembled_candidate_walk_excludes_runtime_and_git_metadata(self):
        fixture = 'sup/tests/fixtures/enforce5/gate-logs/633b48f05c2dc8743aece7fca3c9d683e458410561ab3956a2e6af0bb8b70fa3.log'
        source = ROOT / fixture
        target = self.root / fixture
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        self.git('add', '-f', '--', '.gitignore', fixture)

        # Match _copy_candidate: runtime paths are created empty after copying.
        for name in RUNTIME_FILES:
            runtime = self.root / name
            runtime.parent.mkdir(parents=True, exist_ok=True)
            runtime.touch(exist_ok=True)
        (self.root / '.git' / 'assembled-marker').write_text('metadata\n')

        members = self.candidate_members(self.root, git_free=True)
        self.assertTrue(set(RUNTIME_FILES).isdisjoint(members))
        self.assertNotIn('.git/assembled-marker', members)
        self.git('add', '-f', '--', *sorted(members))
        self.assertEqual(self.git('ls-files', '-ci', '--exclude-standard'), '')

        result = subprocess.run(['git', 'check-ignore', '--no-index', '-q', '--', fixture],
                                cwd=self.root, env=self.env)
        self.assertNotEqual(result.returncode, 0, fixture)

    def test_ignore_policy_never_uses_broad_sup_negation(self):
        text = IGNORE.decode()
        forbidden = {'!/sup/tests/fixtures/**', '!/sup/tests/**'}
        self.assertTrue(forbidden.isdisjoint(text.splitlines()))
        for line in text.splitlines():
            if not line.startswith('!'):
                continue
            pattern = line[1:].lstrip('/')
            if line.endswith('/') or pattern.endswith('/autoreview/cloud/system.md') or pattern.endswith('/autoreview/cloud/pool'):
                continue
            self.assertNotIn('sup/**', pattern, line)
            self.assertNotIn('sup/*', pattern, line)
            self.assertNotEqual(pattern, 'sup', line)


if __name__ == '__main__':
    unittest.main()
