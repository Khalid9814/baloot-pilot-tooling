"""Decision writer entry points publish one verified inventory generation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
INVENTORY = SUP / 'decision_inventory.py'


def env_without_pythonpath(**values):
    env = dict(os.environ)
    env.pop('PYTHONPATH', None)
    env.update(values)
    return env


class DecisionWriterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def cli(self, *args, **kwargs):
        return subprocess.run([sys.executable, '-B', str(INVENTORY), *map(str, args)],
                              env=env_without_pythonpath(), capture_output=True,
                              text=True, timeout=10, **kwargs)

    def published(self):
        return json.loads((self.state / 'decision-inventory.json').read_text())

    def fixture_bin(self, root):
        bindir = root / 'bin'
        bindir.mkdir(exist_ok=True)
        (bindir / 'python3').symlink_to(sys.executable)
        return bindir

    def install_inventory(self, sup):
        shutil.copy2(INVENTORY, sup / 'decision_inventory_real.py')
        shutil.copy2(SUP / 'pr_lifecycle.py', sup / 'pr_lifecycle.py')
        wrapper = '''#!/usr/bin/env python3
import os, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
state = Path(args[1]) if len(args) > 1 else Path('.')
mode = os.environ.get('FIXTURE_FAIL_MODE')
if mode == 'first' and len(args) > 1 and args[0] == 'publish-current':
    stamp = state / '.fixture-publish-failed'
    if not stamp.exists():
        stamp.touch()
        print('fixture publication failure', file=sys.stderr)
        sys.exit(37)
if mode == 'run' and len(args) > 1 and args[0] == 'run':
    command = args[3:] if args[2] == '--' else args[4:]
    result = subprocess.run(command, check=False)
    (state / 'decision-inventory.json').unlink(missing_ok=True)
    if result.returncode:
        sys.exit(result.returncode)
    print('decision inventory publication failed; refusing', file=sys.stderr)
    sys.exit(1)
os.execv(sys.executable, [sys.executable, '-B', str(Path(__file__).with_name('decision_inventory_real.py')), *args])
'''
        (sup / 'decision_inventory.py').write_text(wrapper)
        (sup / 'decision_inventory.py').chmod(0o755)

    def assert_inventory_has(self, state, name, value):
        record = json.loads((state / 'decision-inventory.json').read_text())
        import base64
        self.assertEqual(base64.b64decode(record['files'][name]), value.encode())

    def fixture_run(self, root, writer, failure=None):
        state = root / 'state'; state.mkdir()
        sup = root / 'sup'; sup.mkdir()
        bindir = self.fixture_bin(root)
        env = env_without_pythonpath(BALOOT_STATE=str(state), BALOOT_HOST='khalidWorks',
            FIXTURE_FAIL_MODE='first' if failure == 'publish' else 'never',
            PATH=str(bindir) + ':' + os.environ['PATH'])
        self.install_inventory(sup)
        if writer in ('pr', 'task'):
            pilot = root / 'pilot'; pilot_sup = pilot / 'sup'; pilot_sup.mkdir(parents=True)
            shutil.copy2(sup / 'decision_inventory.py', pilot_sup / 'decision_inventory.py')
            shutil.copy2(sup / 'decision_inventory_real.py', pilot_sup / 'decision_inventory_real.py')
            shutil.copy2(SUP / 'pr_lifecycle.py', pilot_sup / 'pr_lifecycle.py')
            script = pilot_sup / 'light-gate-sync.sh'
            script.write_text((SUP / script.name).read_text().replace(
                '/home/khalid/work/codex-tasks/claude-ledger.md', str(root / 'ledger.md')))
            (pilot_sup / 'decision-sync.sh').write_text('#!/bin/bash\nexit 0\n')
            task = writer == 'task'
            if task:
                (state / 'priority-queue').mkdir()
                (state / 'priority-queue/task.md').write_text('TASK_CODE: ABC-1\nLOCAL GATE: owner exception\n')
                (root / 'ledger.md').write_text('- 2026-11-09T00:00:00Z OWNER chat LIGHT-GATE Question: «(20a)» Answer verbatim: «نعم»\n')
                (bindir / 'gh').write_text('#!/bin/bash\nexit 0\n')
                if failure == 'write': (state / 'github-ci-only-task-ABC-1.tmp').mkdir()
            else:
                (root / 'ledger.md').write_text('')
                (bindir / 'gh').write_text('#!/bin/bash\nprintf "7\\tapp/dependabot\\tfixture\\n"\n')
                if failure == 'write': (state / 'github-ci-only-7.tmp').mkdir()
            (bindir / 'gh').chmod(0o755)
            if failure == 'mv':
                fail_mv=root/'fail-mv.sh'; fail_mv.write_text('mv() { return 29; }\n'); env['BASH_ENV']=str(fail_mv)
            env['FIXTURE_FAIL_MODE'] = 'first' if failure == 'publish' else 'never'
            result = subprocess.run(['bash', str(script)], env=env, capture_output=True, text=True, timeout=15)
        elif writer == 'sync':
            shutil.copy2(SUP / 'decision-sync.sh', sup / 'decision-sync.sh')
            (state / 'fix-round-limit').write_text('5\n')
            result = subprocess.run(['bash', str(sup / 'decision-sync.sh')], env=env,
                                    capture_output=True, text=True, timeout=15)
        else:
            env.update(S=str(state), SUP=str(sup), D=str(root), pr='7', h='abc123',
                       link='ledger:2026-11-20T00:00:00Z', head='abc123def456',
                       FIXTURE_FAIL_MODE='run' if failure == 'publish' else 'never')
            source, needle = ((SUP / 'approve-github.sh', 'owner-approved-github-$pr') if writer == 'approve'
                              else (ROOT / 'gate-summary.sh', 'owner 2026-11-09 light gate after 2 local timeouts'))
            result = self.run_exact_writer_block(source, needle, state=state, env=env)
        return state, result

    def run_exact_writer_block(self, source, needle, *, state, env):
        lines = [line for line in source.read_text().splitlines() if needle in line]
        self.assertEqual(len(lines), 1, f'expected one exact writer line in {source}')
        runner_dir = state.parent / 'snapshot'; runner_dir.mkdir(exist_ok=True)
        runner = runner_dir / (source.name + '.writer.sh')
        self.assertFalse((runner_dir / 'sup/decision_inventory.py').exists())
        body = 'log() { echo \"$*\" >&2; }\nwriter() {\n' + lines[0] + '\n}\nwriter\n' if source.name == 'gate-summary.sh' else lines[0] + '\n'
        runner.write_text('set -euo pipefail\n' + body)
        return subprocess.run(['bash', str(runner)], env=env, capture_output=True, text=True, timeout=10)

    def test_publish_current_success_noop_and_deletion_are_exact(self):
        marker = self.state / 'github-ci-only-7'
        marker.write_text('approved reason\n')
        result = self.cli('publish-current', self.state)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        first = self.published()
        self.assertEqual(first['files']['github-ci-only-7'], 'YXBwcm92ZWQgcmVhc29uCg==')
        again = self.cli('publish-current', self.state)
        self.assertEqual((again.returncode, again.stderr), (0, ''))
        self.assertEqual(self.published(), first)
        marker.unlink()
        removed = self.cli('publish-current', self.state)
        self.assertEqual((removed.returncode, removed.stderr), (0, ''))
        self.assertNotIn('github-ci-only-7', self.published()['files'])

    def test_publish_current_locked_uses_inherited_mutex(self):
        self.state.joinpath('.claimlock.mutex').touch()
        with (self.state / '.claimlock.mutex').open() as lock:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = self.cli('publish-current', self.state, '--locked')
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            self.assertIn('files', self.published())
            fcntl.flock(lock, fcntl.LOCK_UN)

    def test_run_and_run_locked_publish_success_noop_and_deletion(self):
        writer = 'from pathlib import Path; import sys; Path(sys.argv[1], "fix-round-limit").write_text("8\\n")'
        result = self.cli('run', self.state, '--', sys.executable, '-B', '-c', writer, self.state)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        first = self.published()
        self.assertTrue(first['files'])
        with (self.state / '.claimlock.mutex').open() as lock:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
            again = self.cli('run', self.state, '--locked', '--', sys.executable,
                             '-B', '-c', 'pass')
            self.assertEqual((again.returncode, again.stderr), (0, ''))
            self.assertEqual(self.published(), first)
            fcntl.flock(lock, fcntl.LOCK_UN)
        deleter = 'from pathlib import Path; import sys; Path(sys.argv[1], "fix-round-limit").unlink()'
        removed = self.cli('run', self.state, '--', sys.executable, '-B', '-c', deleter, self.state)
        self.assertEqual((removed.returncode, removed.stderr), (0, ''))
        self.assertNotIn('fix-round-limit', self.published()['files'])

    def test_run_command_and_publication_failures_invalidate_manifest(self):
        (self.state / 'fix-round-limit').write_text('old\n')
        self.assertEqual(self.cli('publish-current', self.state).returncode, 0)
        missing = self.cli('run', self.state, '--', str(self.state / 'missing-command'))
        self.assertEqual(missing.returncode, 1)
        self.assertEqual(missing.stderr, 'decision mutation command unavailable; refusing\n')
        self.assertFalse((self.state / 'decision-inventory.json').exists())
        self.assertEqual(self.cli('publish-current', self.state).returncode, 0)
        fail = 'import sys; sys.exit(23)'
        rejected = self.cli('run', self.state, '--', sys.executable, '-B', '-c', fail)
        self.assertEqual((rejected.returncode, rejected.stderr), (23, ''))
        self.assertFalse((self.state / 'decision-inventory.json').exists())

    def test_forced_publication_failure_has_named_refusal_and_invalidates_manifest(self):
        sys.path.insert(0, str(SUP))
        from decision_inventory import run_mutation
        self.assertEqual(self.cli('publish-current', self.state).returncode, 0)
        stderr = tempfile.TemporaryFile(mode='w+t')
        with patch('pr_lifecycle.save', side_effect=OSError('fixture disk failure')), \
             patch('sys.stderr', stderr):
            status = run_mutation(self.state, [sys.executable, '-B', '-c', 'pass'])
        self.assertEqual(status, 1)
        stderr.seek(0)
        self.assertEqual(stderr.read(), 'decision inventory publication failed; refusing\n')
        self.assertFalse((self.state / 'decision-inventory.json').exists())

    def test_light_gate_writers_publish_and_refuse(self):
        markers = {'pr': ('github-ci-only-7', 'owner chat 2026-11-08T20:16:37Z «اعتمد» (claude-ledger, lesson 231; Dependabot PRs) (light-gate-sync, lesson 110)\n'),
                   'task': ('github-ci-only-task-ABC-1', 'packet task.md declares LOCAL GATE owner exception (#1527 c6699296350; lesson 139)\n')}
        for writer, failure in (('pr', None), ('pr', 'write'), ('pr', 'publish'), ('pr', 'mv'),
                                ('task', None), ('task', 'write'), ('task', 'publish'), ('task', 'mv')):
            with self.subTest(writer=writer, failure=failure), tempfile.TemporaryDirectory() as td:
                state, result = self.fixture_run(Path(td), writer, failure)
                marker, contents = markers[writer]
                if failure is None:
                    self.assertEqual((result.returncode, result.stderr), (0, ''))
                    self.assertTrue((state / marker).is_file())
                    self.assert_inventory_has(state, marker, contents)
                else:
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertFalse((state / 'decision-inventory.json').exists())
                    if failure == 'publish':
                        self.assertEqual(result.stderr, 'fixture publication failure\n')
                        if writer == 'task': self.assertTrue((state / marker).exists())
                    elif failure == 'mv':
                        self.assertFalse((state / marker).exists())
                        self.assertEqual((state / (marker + '.tmp')).read_text(), contents)
                    else:
                        line = '58' if writer == 'pr' else '40'
                        self.assertEqual(result.stderr, f'{state.parent}/pilot/sup/light-gate-sync.sh: line {line}: {state}/{marker}.tmp: Is a directory\n')

    def test_run_writers_publish_or_refuse(self):
        expectations = {'approve': ('owner-approved-github-7', 'abc123 ledger:2026-11-20T00:00:00Z abc123def456\n'),
                        'gate': ('github-ci-only-7', 'owner 2026-11-09 light gate after 2 local timeouts (lesson 93); full GitHub CI still required\n')}
        for writer, failure in ((w, f) for w in expectations for f in (None, 'publish')):
            with self.subTest(writer=writer, failure=failure), tempfile.TemporaryDirectory() as td:
                state, result = self.fixture_run(Path(td), writer, failure)
                if failure:
                    self.assertEqual(result.returncode,1);self.assertIn('decision inventory publication failed; refusing',result.stderr)
                    if writer == 'gate': self.assertIn('could not record light gate; refusing',result.stderr)
                    self.assertFalse((state / 'decision-inventory.json').exists())
                else:
                    self.assertEqual(result.returncode,0)
                    if writer == 'gate': self.assertIn('light local gate from now on',result.stderr)
                    self.assert_inventory_has(state, *expectations[writer])

    def test_gate_path_uses_code_root_and_approval_backup_failure_refuses(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);state=root/'state';state.mkdir();sup=root/'sup';sup.mkdir();self.install_inventory(sup)
            env=env_without_pythonpath(S=str(state),D=str(root),pr='7',BALOOT_STATE=str(state),
                PATH=str(self.fixture_bin(root))+':'+os.environ['PATH'])
            result=self.run_exact_writer_block(ROOT/'gate-summary.sh','owner 2026-11-09 light gate after 2 local timeouts',state=state,env=env)
            self.assertEqual(result.returncode,0);self.assertIn('light local gate from now on',result.stderr);self.assertTrue((state/'decision-inventory.json').exists())
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);state=root/'state';state.mkdir();sup=root/'sup';sup.mkdir();self.install_inventory(sup)
            marker=state/'owner-approved-github-7';marker.write_text('old\n');bindir=self.fixture_bin(root)
            (bindir/'cp').write_text('#!/bin/sh\nexit 29\n');(bindir/'cp').chmod(0o755)
            env=env_without_pythonpath(S=str(state),SUP=str(sup),pr='7',h='abc123',link='ledger:x',head='abc123def456',PATH=str(bindir)+':'+os.environ['PATH'])
            result=self.run_exact_writer_block(SUP/'approve-github.sh','owner-approved-github-$pr',state=state,env=env)
            self.assertNotEqual(result.returncode,0);self.assertEqual(marker.read_text(),'old\n')
            self.assertFalse((state/'decision-inventory.json').exists());self.assertFalse(list(state.glob('*.tmp')))

    def test_decision_sync_success_noop_and_deletion_keep_inventory_current(self):
        (self.state / 'fix-round-limit').write_text('5\n')
        script = SUP / 'decision-sync.sh'
        bindir = self.fixture_bin(self.state)
        env = env_without_pythonpath(BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks',
                                     PATH=str(bindir) + ':' + os.environ['PATH'])
        def run():
            return subprocess.run(['bash', str(script)], env=env, capture_output=True,
                                  text=True, timeout=10)
        result = run()
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        first = self.published()
        self.assertTrue(first['files'])
        self.assertEqual(run().returncode, 0)
        self.assertEqual(self.published(), first)
        (self.state / 'fix-round-limit').unlink()
        removed = run()
        self.assertEqual((removed.returncode, removed.stderr), (0, ''))
        self.assertNotIn('fix-round-limit', self.published()['files'])

    def test_decision_sync_publishes_and_refuses(self):
        for failure in (None, 'publish'):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as td:
                state, result = self.fixture_run(Path(td), 'sync', failure)
                if failure:
                    self.assertEqual((result.returncode, result.stderr), (37, 'fixture publication failure\n'))
                    self.assertFalse((state / 'decision-inventory.json').exists())
                else:
                    self.assertEqual((result.returncode, result.stderr), (0, ''))
                    self.assertIn('fix-round-limit', json.loads((state / 'decision-inventory.json').read_text())['files'])


if __name__ == '__main__':
    unittest.main()
