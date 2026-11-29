"""Periodic cleanup recovery uses the lesson writer's durable journal."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from sup.tests.test_audit8_b10_lessons import LessonAppend, TEXT

REPO = Path(__file__).resolve().parents[2]
REFUSAL = 'REFUSE: invalid lesson transaction; retain intent and reconcile'


class RecoveryTick(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.script, self.source, self.queue = LessonAppend().fixture(self.root)
        self.pilot = self.source.parents[1]
        self.rules = self.source.parent
        self.pending = self.rules / '.standing-lessons.pending'
        self.lock = self.rules / 'standing-lessons.md.lock'
        self.lock.touch()

    def stage(self, destination=None):
        hook = self.root / 'hook'
        hook.mkdir(exist_ok=True)
        (hook / 'sitecustomize.py').write_text(
            'import os\noriginal=os.replace\n'
            'def replace(src,dst):\n'
            '    if str(dst)==os.environ["CRASH_DEST"]: os._exit(71)\n'
            '    return original(src,dst)\n'
            'os.replace=replace\n')
        env = dict(os.environ, PYTHONPATH=str(hook),
                   CRASH_DEST=str(destination or self.source))
        result = subprocess.run(['bash', str(self.script), TEXT], env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 71, result.stderr)
        return json.loads(self.pending.read_text())

    def cli(self, *args):
        env = dict(os.environ, PYTHONPATH=str(self.pilot / 'sup'))
        return subprocess.run([sys.executable, '-B', '-m', 'lessons.recovery',
                               *args], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=10)

    def copied_tick(self, barrier=False):
        tree = self.root / 'copy'
        if not tree.exists():
            shutil.copytree(self.pilot, tree)
            shutil.copy2(REPO / 'clean-runs.sh', tree / 'clean-runs.sh')
        (tree / 'baloot-state').mkdir(exist_ok=True)
        (tree / 'baloot-state/.last-deep-clean').touch()
        shutil.copytree(REPO / 'sup/lessons', tree / 'sup/lessons', dirs_exist_ok=True)
        shutil.copy2(REPO / 'sup/reap.py', tree / 'sup/reap.py')
        reap = tree / 'sup/reap.py'
        reap.write_text('from pathlib import Path\nPath("' + str(tree / 'clean-runs.log') + '").open("a").write("reaper\\n")\n')
        clean = tree / 'clean-runs.sh'
        script = clean.read_text().replace('/usr/bin/python3', sys.executable)
        script = script.replace('/home/khalid/work/codex-tasks/sknana-cmd', str(self.queue))
        for live, local in (
            ('/home/khalid/work/baloot-cache', str(self.root / 'cache')),
            ('/home/khalid/.cache/baloot-npm', str(self.root / 'npm')),
            ('/home/khalid/work/baloot-autopilot3', str(tree)),
        ):
            script = script.replace(live, local)
        if barrier:
            reap.write_text('from pathlib import Path\nPath("' + str(self.root / 'barrier') + '").touch()\n'
                            'Path("' + str(tree / 'clean-runs.log') + '").open("a").write("reaper\\n")\n')
        clean.write_text(script)
        (tree / 'sup/tmp-clean.sh').write_text('#!/bin/bash\nexit 0\n')
        (tree / 'sup/tmp-clean.sh').chmod(0o755)
        return tree

    def run_tick(self, tree, timeout=10):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        return subprocess.run(['bash', str(tree / 'clean-runs.sh')], cwd=self.root,
                              env=env, capture_output=True, text=True, timeout=timeout)

    def test_nonblocking_cli_recovers_real_pending_generation(self):
        self.stage()
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.pending.exists())
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)

    def test_invalid_pending_generation_is_retained_and_refused(self):
        self.pending.write_text('{}')
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), REFUSAL)
        self.assertEqual(self.pending.read_text(), '{}')

    def test_installer_intent_is_refused_and_retained(self):
        intent = {'operation': 'ap3-sync', 'manifest_sha256': '0' * 64}
        self.pending.write_text(json.dumps(intent))
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), REFUSAL)
        self.assertEqual(json.loads(self.pending.read_text()), intent)

    def test_missing_lesson_lock_refuses_and_tick_stops(self):
        self.pending.write_text('{}')
        self.lock.unlink()
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), REFUSAL)
        self.assertEqual(self.pending.read_text(), '{}')
        tree = self.copied_tick()
        copied_pending = tree / 'rules/.standing-lessons.pending'
        self.assertEqual(copied_pending.read_text(), '{}')
        result = self.run_tick(tree)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((tree / 'clean-runs.log').read_text().splitlines(),
                         ['reaper', REFUSAL])
        self.assertTrue(copied_pending.exists())

    def test_recover_pending_missing_lock_keeps_existing_exception(self):
        self.lock.unlink()
        with self.assertRaises(FileNotFoundError):
            from sup.lessons import recovery
            recovery.recover_pending(self.rules, self.queue)

    def test_missing_queue_keeps_valid_journal_and_refuses(self):
        self.stage()
        shutil.rmtree(self.queue)
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), REFUSAL)
        self.assertTrue(self.pending.exists())

    def test_legacy_usage_text_is_preserved(self):
        result = self.cli(str(self.rules))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), 'usage: recovery.py <rules> <queue>')

    def test_legacy_two_argument_mode_keeps_lockfree_call(self):
        self.stage()
        result = self.cli(str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.pending.exists())

    def test_cleanup_tick_recovers_real_pending_generation(self):
        self.stage()
        tree = self.copied_tick()
        result = self.run_tick(tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((tree / 'rules/.standing-lessons.pending').exists())
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)

    def test_invalid_cleanup_tick_propagates_refusal(self):
        self.pending.write_text('{}')
        tree = self.copied_tick()
        result = self.run_tick(tree)
        self.assertNotEqual(result.returncode, 0)
        log = (tree / 'clean-runs.log').read_text().splitlines()
        self.assertEqual(log, ['reaper', REFUSAL])
        self.assertEqual(self.pending.read_text(), '{}')

    def test_reaper_runs_before_lesson_recovery(self):
        self.pending.write_text('{}')
        tree = self.copied_tick()
        self.run_tick(tree)
        self.assertEqual((tree / 'clean-runs.log').read_text().splitlines()[0], 'reaper')

    def test_cleanup_tick_defers_without_waiting_for_active_writer(self):
        self.stage()
        tree = self.copied_tick(barrier=True)
        copied_lock = tree / 'rules/standing-lessons.md.lock'
        descriptor = os.open(copied_lock, os.O_RDONLY)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        copied_pending = tree / 'rules/.standing-lessons.pending'
        before = copied_pending.read_bytes()
        process = subprocess.Popen(['bash', str(tree / 'clean-runs.sh')], cwd=self.root,
                                   env={key: value for key, value in os.environ.items()
                                        if key != 'PYTHONPATH'},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 5
            while not (self.root / 'barrier').exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue((self.root / 'barrier').exists())
            out, err = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, (out, err))
            self.assertEqual(err, '')
            self.assertEqual(copied_pending.read_bytes(), before)
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)
        result = self.run_tick(tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(copied_pending.exists())

    def test_cleanup_keeps_minimal_fake_pilot_green(self):
        tree = self.root / 'minimal'
        tree.mkdir()
        (tree / 'baloot-state').mkdir()
        (tree / 'baloot-state/.last-deep-clean').touch()
        shutil.copy2(REPO / 'clean-runs.sh', tree / 'clean-runs.sh')
        (tree / 'sup').mkdir()
        (tree / 'sup/reap.py').write_text('raise SystemExit(0)\n')
        (tree / 'sup/tmp-clean.sh').write_text('#!/bin/bash\nexit 0\n')
        (tree / 'sup/tmp-clean.sh').chmod(0o755)
        clean = tree / 'clean-runs.sh'
        clean.write_text(clean.read_text().replace('/usr/bin/python3', sys.executable))
        result = self.run_tick(tree)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
