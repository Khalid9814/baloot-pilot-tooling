"""Queue chooser rejects symlinks without reading their targets."""
import json
import os
from pathlib import Path
import stat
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

    def admission_args(self):
        return SimpleNamespace(state=self.state, plan=self.root/'plan.json',
                               completions=self.root/'completions.tsv', receipt=self.root/'receipt',
                               ledger=self.root/'ledger', chain=self.root/'chain',
                               comment_command_json=None, repo=self.root)

    @staticmethod
    def nonblocking_regular_hash_guard(path):
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise AssertionError(f'admission snapshot opened non-regular target: {path}')
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            import hashlib
            return hashlib.sha256(b''.join(chunks)).hexdigest()
        finally:
            os.close(fd)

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

    def test_MUTATION_NONQUEUE_SYMLINK_UNGUARDED(self):
        leases = self.state/'task-leases'
        leases.mkdir()
        directory = self.outside/'directory'
        directory.mkdir()
        (self.state/'owner-directory').symlink_to(directory, target_is_directory=True)
        (leases/'x.md').symlink_to(directory, target_is_directory=True)
        fifo = self.outside/'pipe'
        os.mkfifo(fifo)
        (leases/'fifo.md').symlink_to(fifo)
        (self.state/'owner-pipe').symlink_to(fifo)

        with patch.object(PN, 'sha256_file', side_effect=self.nonblocking_regular_hash_guard):
            identities = PN.admission_inputs(self.admission_args())
        self.assertIsNone(identities[str(self.state/'owner-directory')])
        self.assertIsNone(identities[str(leases/'x.md')])
        self.assertIsNone(identities[str(leases/'fifo.md')])
        self.assertIsNone(identities[str(self.state/'owner-pipe')])

    def test_symlinked_queue_root_entries_are_metadata_only(self):
        queue = self.state/'priority-queue'
        queue.rmdir()
        queue.symlink_to(self.outside, target_is_directory=True)
        target = self.outside/'linked-root.md'
        target.write_text('first payload\n')
        entry = queue/'linked-root.md'
        args = self.admission_args()
        with patch.object(PN, 'sha256_file', side_effect=self.nonblocking_regular_hash_guard) as hash_file:
            identities = PN.admission_inputs(args)
        self.assertIsNotNone(identities[str(entry)])
        hash_file.assert_not_called()

    def test_nonregular_queue_children_are_metadata_only(self):
        directory = self.state/'priority-queue'/'folder.md'
        directory.mkdir()
        fifo = self.state/'priority-queue'/'pipe.md'
        os.mkfifo(fifo)
        args = self.admission_args()
        with patch.object(PN, 'sha256_file', side_effect=self.nonblocking_regular_hash_guard) as hash_file:
            identities = PN.admission_inputs(args)
        self.assertIsNotNone(identities[str(directory)])
        self.assertIsNotNone(identities[str(fifo)])
        hash_file.assert_not_called()

    def test_plan_inputs_has_one_final_newline(self):
        source = Path(plan_inputs.__file__).read_bytes()
        self.assertTrue(source.endswith(b'\n'))
        self.assertFalse(source.endswith(b'\n\n'))


if __name__ == '__main__':
    unittest.main()
