"""Bounded lock journal and record reads through the production CLI."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
REPO = SUP.parent
sys.path.insert(0, str(SUP))
from plan_locks import Locks

CAP = 512 * 1024
UNSAFE = 'unsafe lock input; keep locks and reconcile'
NESTING = 'lock JSON nesting limit exceeded; keep locks and reconcile'


class PlanLockRecordBoundsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'locks'
        self.root.mkdir()
        self.sid = 'bounded-slice'
        self.row = dict(path='one.py', slice_id=self.sid,
                        acquired=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), pr=None)
        self.record = self.root / (hashlib.sha256(b'one.py').hexdigest() + '.json')

    def cli(self, timeout=10):
        clean = {'PATH': os.environ.get('PATH', ''), 'HOME': str(self.base / 'home'),
                 'PYTHONPATH': str(SUP), 'BALOOT_HOST': 'khalidWorks', 'BALOOT2_SHADOW': '1'}
        Path(clean['HOME']).mkdir(exist_ok=True)
        return subprocess.run([sys.executable, '-B', str(SUP / 'plan-bind-locks.py'), self.sid, '42',
                               '--locks', str(self.root)], cwd=REPO, env=clean,
                              capture_output=True, text=True, timeout=timeout)

    def snapshot(self):
        rows = {}
        for path in self.root.iterdir():
            if path.name == '.choose.lock':
                continue
            if path.is_symlink():
                rows[path.name] = ('symlink', os.readlink(path))
            elif stat.S_ISFIFO(path.lstat().st_mode):
                rows[path.name] = ('fifo',)
            else:
                rows[path.name] = path.read_bytes()
        return rows

    def refuse_unchanged(self, message=UNSAFE):
        before = self.snapshot()
        result = self.cli()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertEqual(self.snapshot(), before)

    def test_missing_and_valid_pending_compatibility(self):
        self.assertEqual(self.cli().returncode, 0)
        self.record.write_text(json.dumps(self.row))
        journal = {'version': 1, 'changes': [{'before': self.row, 'after': dict(self.row, pr=42)}]}
        self.record.write_text(json.dumps(self.row))
        (self.root / '.pending').write_text(json.dumps(journal))
        self.assertEqual(self.cli().returncode, 0)
        self.assertEqual(json.loads(self.record.read_text())['pr'], 42)
        self.assertFalse((self.root / '.pending').exists())

    def test_symlinked_ancestor_root_is_positive_control(self):
        real_parent = self.base / 'real-parent'
        (real_parent / 'locks').mkdir(parents=True)
        linked_parent = self.base / 'linked-parent'
        linked_parent.symlink_to(real_parent, target_is_directory=True)
        self.root = linked_parent / 'locks'
        self.assertEqual(self.cli().returncode, 0)

    def test_pending_leaf_symlink_refuses_without_changes(self):
        target = self.base / 'journal'
        target.write_text('{}')
        (self.root / '.pending').symlink_to(target)
        self.refuse_unchanged()

    def test_dangling_symlink_and_fifo_refuse_without_changes(self):
        (self.root / '.pending').symlink_to(self.base / 'absent')
        self.refuse_unchanged()
        (self.root / '.pending').unlink()
        os.mkfifo(self.root / '.pending')
        self.refuse_unchanged()

    def test_pending_over_cap_refuses_without_changes(self):
        raw = b'{"version":1,"changes":[]}' + b' ' * CAP
        (self.root / '.pending').write_bytes(raw)
        self.refuse_unchanged()

    def test_replay_member_over_cap_is_bounded_not_conflict(self):
        after = dict(self.row, pr=42)
        self.record.write_bytes(b' ' * (CAP + 1))
        journal = {'version': 1, 'changes': [{'before': None, 'after': after}]}
        (self.root / '.pending').write_text(json.dumps(journal))
        self.refuse_unchanged()

    def test_replay_member_symlink_refuses_without_changes(self):
        after = dict(self.row, pr=42)
        self.record.symlink_to(self.base / 'missing-row')
        journal = {'version': 1, 'changes': [{'before': None, 'after': after}]}
        (self.root / '.pending').write_text(json.dumps(journal))
        self.refuse_unchanged()

    def test_changed_input_refuses_without_changes(self):
        from watchdog_parts import notification_delivery
        self.record.write_text(json.dumps(self.row))
        for error in (ValueError('changed'), OSError(5, 'changed')):
            with self.subTest(error=type(error).__name__), patch.object(
                    notification_delivery, 'read', side_effect=error):
                with self.assertRaisesRegex(ValueError, '^' + UNSAFE + '$'):
                    Locks(self.root, int(time.time()), [], lambda _: None, lambda _: True).records()

    def test_deeply_nested_under_cap_journal_refuses(self):
        (self.root / '.pending').write_bytes(b'[' * 12000 + b']' * 12000)
        self.refuse_unchanged(NESTING)

    def test_exact_cap_record_enumerates_via_bind_cli(self):
        row = dict(self.row)
        # Tune the sole variable field to make the serialized row exactly the cap.
        row['slice_id'] = 'x' * (CAP - len(json.dumps(row, separators=(',', ':')).encode()))
        raw = json.dumps(row, separators=(',', ':')).encode()
        if len(raw) < CAP:
            row['slice_id'] += 'x' * (CAP - len(raw))
            raw = json.dumps(row, separators=(',', ':')).encode()
        self.assertEqual(len(raw), CAP)
        self.record.write_bytes(raw)
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.record.read_bytes(), raw)

    def test_enumeration_symlink_fifo_over_cap_refuse_without_changes(self):
        self.record.symlink_to(self.base / 'missing')
        self.refuse_unchanged()
        self.record.unlink()
        os.mkfifo(self.record)
        self.refuse_unchanged()
        self.record.unlink()
        self.record.write_bytes(b' ' * (CAP + 1))
        self.refuse_unchanged()

    def test_regular_in_cap_enumeration_succeeds(self):
        self.record.write_text(json.dumps(self.row))
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.record.read_text())['pr'], 42)


if __name__ == '__main__':
    unittest.main()
