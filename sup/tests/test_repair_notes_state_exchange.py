"""Unsealed repair diagnostics survive the production periodic state exchange."""
import json
from pathlib import Path
import tempfile
import unittest

from sup import state_generation as state


class RepairNotesExchange(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.worker, self.central = root/'worker', root/'central'
        self.worker.mkdir()
        self.central.mkdir()
        self.name = 'repair-notes-7.md'

    def snapshots(self):
        return (state.snapshot(self.worker, 'sknana'),
                state.snapshot(self.central, 'khalidWorks'))

    def test_worker_only_selfcheck_diagnostic_survives_and_transfers(self):
        raw = '# Author self-check failed\ncompiler error in source\n'
        (self.worker/self.name).write_text(raw)
        (self.worker/'working-7').write_text('123')
        local, remote = self.snapshots()
        delta = state.exchange(local, remote)
        self.assertNotIn(self.name, delta['pull']['deleted'])
        self.assertIn(self.name, delta['push']['files'])
        state.install(self.worker, delta['pull'], local)
        state.install(self.central, delta['push'], remote)
        self.assertEqual((self.worker/self.name).read_text(), raw)
        self.assertEqual((self.central/self.name).read_text(), raw)
        self.assertFalse(state.authoritative(self.name, 7))

    def test_active_claim_defers_incoming_notes_and_deletion(self):
        for marker in ('working-7', 'claimlock-7'):
            with self.subTest(marker=marker):
                (self.worker/self.name).write_text('worker diagnostic')
                (self.central/self.name).write_text('central diagnostic')
                path = self.worker/marker
                path.mkdir() if marker.startswith('claimlock') else path.write_text('123')
                local, remote = self.snapshots()
                # A common old revision permits a pull, but not over an active writer.
                delta = state.exchange(local, remote, {self.name:local['files'][self.name]['sha256']})
                result = state.install(self.worker, delta['pull'], local)
                self.assertIn(self.name, result['reconciliation']['deferred'])
                self.assertEqual((self.worker/self.name).read_text(), 'worker diagnostic')
                local = state.snapshot(self.worker, 'sknana')
                result = state.install(self.worker, dict(version=1, files={}, deleted=[self.name]), local)
                self.assertIn(self.name, result['reconciliation']['deferred'])
                self.assertEqual((self.worker/self.name).read_text(), 'worker diagnostic')
                path.rmdir() if path.is_dir() else path.unlink()

    def test_unknown_divergent_notes_quarantine_both_versions(self):
        (self.worker/self.name).write_text('worker diagnostic')
        (self.central/self.name).write_text('central diagnostic')
        local, remote = self.snapshots()
        delta = state.exchange(local, remote)
        self.assertIn(self.name, delta['pull']['record_conflicts'])
        for root, incoming, baseline in ((self.worker, delta['pull'], local),
                                          (self.central, delta['push'], remote)):
            state.install(root, incoming, baseline)
            alert = next(root.glob('ALERTS-state-record-*.json'))
            self.assertEqual(json.loads(alert.read_text())['status'], 'quarantined')
            retained = [p.read_text() for p in (root/'.state-conflicts').rglob(self.name)]
            self.assertCountEqual(retained, ['worker diagnostic', 'central diagnostic'])
        self.assertEqual((self.worker/self.name).read_text(), 'worker diagnostic')
        self.assertEqual((self.central/self.name).read_text(), 'central diagnostic')

    def test_known_common_revision_pushes_new_worker_diagnostics(self):
        (self.worker/self.name).write_text('new worker diagnostic')
        (self.central/self.name).write_text('old shared diagnostic')
        local, remote = self.snapshots()
        delta = state.exchange(local, remote, {self.name:remote['files'][self.name]['sha256']})
        state.install(self.central, delta['push'], remote)
        self.assertEqual((self.central/self.name).read_text(), 'new worker diagnostic')


if __name__ == '__main__':
    unittest.main()
