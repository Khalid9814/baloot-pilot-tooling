"""Periodic cleanup recovery uses the lesson writer's durable journal."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.tests import test_audit8_b10_lessons
from sup import code_generation

REPO = Path(__file__).resolve().parents[2]
REFUSAL = 'REFUSE: invalid lesson transaction; retain intent and reconcile'


class RecoveryTick(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.script, self.source, self.queue = test_audit8_b10_lessons.LessonAppend().fixture(self.root)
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
            '    if str(dst)==os.environ["CRASH_DEST"]:\n'
            '        os._exit(71)\n'
            '    return original(src,dst)\n'
            'os.replace=replace\n')
        env = dict(os.environ, PYTHONPATH=str(hook),
                   CRASH_DEST=str(destination or self.source))
        result = subprocess.run(['bash', str(self.script), test_audit8_b10_lessons.TEXT], env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 71, result.stderr)
        return json.loads(self.pending.read_text())

    def cli(self, *args):
        env = dict(os.environ, PYTHONPATH=str(self.pilot / 'sup'))
        return subprocess.run([sys.executable, '-B', '-m', 'lessons.recovery',
                               *args], cwd=self.root, env=env,
                              capture_output=True, text=True, timeout=10)

    def copied_tick(self):
        tree = self.root / 'copy'
        if not tree.exists():
            shutil.copytree(self.pilot, tree)
            shutil.copy2(REPO / 'clean-runs.sh', tree / 'clean-runs.sh')
        (tree / 'baloot-state').mkdir(exist_ok=True)
        (tree / 'baloot-state/.last-deep-clean').touch()
        shutil.copytree(REPO / 'sup/lessons', tree / 'sup/lessons', dirs_exist_ok=True)
        shutil.copy2(REPO / 'sup/reap.py', tree / 'sup/reap.py')
        reap = tree / 'sup/reap.py'
        reap.write_text(
            'from pathlib import Path\n'
            + 'Path("' + str(tree / 'clean-runs.log') + '").open("a").write("reaper\\n")\n'
        )
        clean = tree / 'clean-runs.sh'
        script = clean.read_text()
        replacements = [
            ('/usr/bin/python3', sys.executable, 2),
            ('/tmp/baloot-clean-runs.lock', str(self.root / 'clean-runs.lock'), 1),
            ('/home/khalid/work/codex-tasks/sknana-cmd', str(self.queue), 1),
        ]
        for live, local in (
            ('/home/khalid/work/baloot-cache', str(self.root / 'cache')),
            ('/home/khalid/.cache/baloot-npm', str(self.root / 'npm')),
        ):
            count = 2 if live == '/home/khalid/.cache/baloot-npm' else 1
            replacements.append((live, local, count))
        for live, local, count in replacements:
            self.assertEqual(script.count(live), count, live)
            script = script.replace(live, local)
        self.assertNotIn('/tmp/baloot-clean-runs.lock', script)
        self.assertNotIn('/home/khalid', script)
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

    def test_regular_lock_cli_recovers_pending(self):
        self.stage()
        self.assertFalse(self.lock.is_symlink())
        result = self.cli('--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.pending.exists())

    def test_generated_lock_alias_cli_opens_stable_lock(self):
        self.stage()
        root = self.root / 'landed'
        contents = {
            'baloot-autopilot3/rules/standing-lessons.md': (self.rules / 'standing-lessons.md').read_bytes(),
            'baloot-autopilot3/sup/recovery.py': (REPO / 'sup/lessons/recovery.py').read_bytes(),
            'baloot-autopilot3/sup/lesson_index.py': (REPO / 'sup/lesson_index.py').read_bytes(),
            'baloot-autopilot3/sup/lesson_inventory.py': (REPO / 'sup/lesson_inventory.py').read_bytes(),
        }
        for name in test_audit8_b10_lessons.li.FILES:
            contents['baloot-autopilot3/rules/' + name] = (self.rules / name).read_bytes()
        generation = code_generation.materialize(root, contents, 'd' * 40)
        rules = generation / 'baloot-autopilot3/rules'
        alias = rules / 'standing-lessons.md.lock'
        self.assertTrue(alias.is_symlink())
        self.assertTrue(alias.resolve().is_file())
        env = dict(os.environ, PYTHONPATH=str(generation / 'baloot-autopilot3/sup'))
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'recovery', '--nonblocking', str(rules), str(self.queue)],
            cwd=self.root, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((rules / '.standing-lessons.pending').exists())
        self.assertTrue(self.pending.exists())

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
        from sup.lessons import recovery
        with self.assertRaises(FileNotFoundError):
            recovery.recover_pending(self.rules, self.queue)

    def test_nonmissing_lock_oserror_is_not_mapped_to_refusal(self):
        hook = self.root / 'hook'
        hook.mkdir()
        (hook / 'sitecustomize.py').write_text(
            'import os\noriginal=os.open\n'
            'def open_file(path, flags, mode=0o777, *, dir_fd=None):\n'
            '    if str(path)==os.environ["FAIL_LOCK"]:\n'
            '        raise OSError("simulated non-missing lock error")\n'
            '    return original(path, flags, mode, dir_fd=dir_fd)\n'
            'os.open=open_file\n'
        )
        env = dict(os.environ, PYTHONPATH=str(hook) + ':' + str(self.pilot / 'sup'),
                   FAIL_LOCK=str(self.lock))
        result = subprocess.run(
            [sys.executable, '-B', '-m', 'lessons.recovery', '--nonblocking',
             str(self.rules), str(self.queue)],
            cwd=self.root, env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(REFUSAL, result.stderr)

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
        self.lock.unlink()
        result = self.cli(str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.pending.exists())

    def test_duplicate_nonblocking_flag_keeps_usage(self):
        result = self.cli('--nonblocking', '--nonblocking', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), 'usage: recovery.py <rules> <queue>')

    def test_more_than_two_positionals_keeps_usage(self):
        result = self.cli('--nonblocking', str(self.rules), str(self.queue), 'extra')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), 'usage: recovery.py <rules> <queue>')

    def test_argparse_usage_and_program_text_for_option_like_path(self):
        result = self.cli('--nonblocking', '-x', str(self.rules), str(self.queue))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            'usage: recovery.py <rules> <queue>\n'
            'recovery.py: error: unrecognized arguments: -x\n',
        )

    def test_cleanup_tick_recovers_real_pending_generation(self):
        self.stage()
        tree = self.copied_tick()
        result = self.run_tick(tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((tree / 'rules/.standing-lessons.pending').exists())
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)

    def test_cleanup_queues_marker_in_sibling_queue(self):
        self.stage()
        tree = self.copied_tick()
        result = self.run_tick(tree)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)
        self.assertFalse(list((tree / 'rules').glob('*.cmd')))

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
        tree = self.copied_tick()
        copied_lock = tree / 'rules/standing-lessons.md.lock'
        descriptor = os.open(copied_lock, os.O_RDONLY)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        copied_pending = tree / 'rules/.standing-lessons.pending'
        before = copied_pending.read_bytes()
        try:
            result = self.run_tick(tree)
            self.assertEqual(result.returncode, 0, result.stderr)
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
