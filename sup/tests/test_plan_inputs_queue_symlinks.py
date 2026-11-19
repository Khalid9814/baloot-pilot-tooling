"""Queue chooser rejects symlinks without reading their targets."""
import json
from pathlib import Path
import tempfile
import unittest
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


if __name__ == '__main__':
    unittest.main()
