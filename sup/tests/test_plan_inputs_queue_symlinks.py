"""Queue chooser rejects symlinks without reading their targets."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from sup.tests.test_plan_enforcement import PN
import plan_inputs


class QueueSymlinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = self.root/'state'
        for name in ('priority-queue', 'dedicated-queue'):
            (self.state/name).mkdir(parents=True, exist_ok=True)
        self.outside = self.root/'outside'
        self.outside.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def packet(self, path, task):
        path.write_text(f'EXPECTED_FILES: src/{task}.ts\n')

    def test_queue_symlinks_are_quarantined_without_reading_targets(self):
        regular = self.state/'priority-queue'/'regular.md'
        self.packet(regular, 'regular')
        target = self.outside/'secret.md'
        self.packet(target, 'secret-content')
        leaf = self.state/'priority-queue'/'linked.md'
        leaf.symlink_to(target)
        dangling = self.state/'priority-queue'/'dangling.md'
        dangling.symlink_to(self.outside/'missing.md')
        queue = self.state/'dedicated-queue'
        queue.rmdir()
        queue.symlink_to(self.outside, target_is_directory=True)

        valid, quarantined = plan_inputs.queue_inventory(self.state)
        self.assertEqual([row[0] for row in valid], [regular])
        rows = {row['packet']: row for row in quarantined}
        self.assertEqual(set(rows), {'priority-queue/linked.md', 'priority-queue/dangling.md', 'dedicated-queue'})
        for row in rows.values():
            self.assertEqual(set(row), {'status', 'packet', 'reason', 'remedy'})
            self.assertNotIn(str(self.outside), json.dumps(row))
        self.assertNotIn('secret-content', json.dumps(quarantined))

        dangling_alert = next(p for p in self.state.glob('ALERTS-queue-packet-*.json')
                              if json.loads(p.read_text())['packet'] == 'priority-queue/dangling.md')
        self.assertEqual(json.loads(dangling_alert.read_text())['status'], 'QUARANTINED')
        dangling.unlink()
        leaf.unlink()
        plan_inputs.reconcile_alerts(self.state)
        for packet in ('priority-queue/linked.md', 'priority-queue/dangling.md'):
            alert = next(p for p in self.state.glob('ALERTS-queue-packet-*.json')
                         if json.loads(p.read_text())['packet'] == packet)
            self.assertEqual(json.loads(alert.read_text())['status'], 'RESOLVED')
        self.assertNotIn('Remove the symlink', json.dumps(quarantined))

    def test_fifo_packet_is_opened_nonblocking_and_quarantined(self):
        fifo = self.state/'priority-queue'/'pipe.md'
        os.mkfifo(fifo)
        real_open = os.open
        flags_seen = []

        def track_open(path, flags, *args, **kwargs):
            if Path(path) == fifo:
                flags_seen.append(flags)
                flags |= os.O_NONBLOCK
            return real_open(path, flags, *args, **kwargs)

        with patch.object(plan_inputs.os, 'open', side_effect=track_open):
            valid, quarantined = plan_inputs.queue_inventory(self.state)
        self.assertEqual(valid, [])
        row = next(row for row in quarantined if row['packet'] == 'priority-queue/pipe.md')
        self.assertEqual(row['reason'], 'queue packet is not a regular file')
        self.assertTrue(flags_seen)
        self.assertTrue(flags_seen[0] & os.O_NONBLOCK)
        self.assertEqual(row['remedy'], 'Replace this entry with a regular queue packet.')

    def test_root_alert_resolves_when_symlink_root_is_replaced_by_directory(self):
        queue = self.state/'priority-queue'
        queue.rmdir()
        queue.symlink_to(self.outside, target_is_directory=True)
        plan_inputs.queue_inventory(self.state)
        alert = next(p for p in self.state.glob('ALERTS-queue-packet-*.json')
                     if json.loads(p.read_text())['packet'] == 'priority-queue')
        self.assertEqual(json.loads(alert.read_text())['status'], 'QUARANTINED')
        queue.unlink()
        queue.mkdir()
        plan_inputs.reconcile_alerts(self.state)
        row = json.loads(alert.read_text())
        self.assertEqual(row['status'], 'RESOLVED')
        self.assertEqual(row['resolution'], 'queue root replaced with safe directory')

    def test_admission_snapshot_changes_when_queue_symlink_is_retargeted(self):
        for name in ('first.md', 'second.md'):
            (self.outside/name).write_text('EXPECTED_FILES: src/same.ts\n')
        link = self.state/'priority-queue'/'candidate.md'
        link.symlink_to(self.outside/'first.md')
        args = SimpleNamespace(state=self.state, plan=self.root/'plan.json',
                               completions=self.root/'completions.tsv', receipt=self.root/'receipt',
                               ledger=self.root/'ledger', chain=self.root/'chain',
                               comment_command_json=None, repo=self.root)
        before = PN.admission_inputs(args)
        link.unlink()
        link.symlink_to(self.outside/'second.md')
        after = PN.admission_inputs(args)
        self.assertNotEqual(before[str(link)], after[str(link)])

    def test_admission_snapshot_tracks_symlinked_claim_target_bytes(self):
        target = self.outside/'claim.md'
        target.write_text('claim bytes one\n')
        link = self.state/'claims'/'slot1'
        link.parent.mkdir(exist_ok=True)
        link.symlink_to(target)
        args = SimpleNamespace(state=self.state, plan=self.root/'plan.json',
                               completions=self.root/'completions.tsv', receipt=self.root/'receipt',
                               ledger=self.root/'ledger', chain=self.root/'chain',
                               comment_command_json=None, repo=self.root)
        before = PN.admission_inputs(args)
        target.write_text('claim bytes two\n')
        after = PN.admission_inputs(args)
        self.assertNotEqual(before[str(link)], after[str(link)])

    def test_plan_inputs_has_one_final_newline(self):
        source = Path(plan_inputs.__file__).read_bytes()
        self.assertTrue(source.endswith(b'\n'))
        self.assertFalse(source.endswith(b'\n\n'))


if __name__ == '__main__':
    unittest.main()
