"""Decision writer entry points publish one verified inventory generation."""
import json
import os
from pathlib import Path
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

    def test_all_decision_writers_use_inventory_publication_contract(self):
        sources = {
            'light-gate-sync.sh': (SUP / 'light-gate-sync.sh').read_text(),
            'decision-sync.sh': (SUP / 'decision-sync.sh').read_text(),
            'approve-github.sh': (SUP / 'approve-github.sh').read_text(),
            'gate-summary.sh': (ROOT / 'gate-summary.sh').read_text(),
        }
        self.assertEqual(sources['decision-sync.sh'].count('decision_inventory.py" publish-current "$S"'), 1)
        self.assertEqual(sources['light-gate-sync.sh'].count('decision_inventory.py" publish-current "$S" --locked'), 2)
        self.assertIn('decision_inventory.py" run "$S" -- bash -c', sources['approve-github.sh'])
        self.assertIn('decision_inventory.py" run "$S" -- bash -c', sources['gate-summary.sh'])
        self.assertIn('&& PYTHONDONTWRITEBYTECODE=1 python3 -B', sources['light-gate-sync.sh'])
        self.assertNotIn('publish-current "$S" || true', sources['decision-sync.sh'])

    def test_decision_sync_success_noop_and_deletion_keep_inventory_current(self):
        (self.state / 'fix-round-limit').write_text('5\n')
        script = SUP / 'decision-sync.sh'
        env = env_without_pythonpath(BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks')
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


if __name__ == '__main__':
    unittest.main()
