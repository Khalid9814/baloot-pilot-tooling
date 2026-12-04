"""Incident identity checks for central repair credit re-gating."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
for path in (ROOT, SUP):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from primary_evidence import seal
from pr_lifecycle import load, save
from repair_lifecycle.regate import HeadObservation, completed, pending, require
from sup.tests import repair_credit_fixture as fixture


class CreditRegateIncidentIdentity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'baloot-state'
        self.state.mkdir()
        self.attempts = fixture.seed(self.root)
        proof, sha = fixture.credit_proof(self.root, self.attempts)
        result = fixture.credit(self.root, proof, sha)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.row = load(self.state, 7)
        self.credit_id = self.row['credit_regate'][0]['credit']

    def seal_fresh_evidence(self, run):
        path = self.state / 'evidence-7.md'
        path.write_text('fresh gate evidence\n')
        seal(path, 7, 'a' * 40, run)
        return dict(head='a' * 40, run=run, sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def regate(self, payload):
        with patch('primary_evidence.current_head', return_value='a' * 40):
            return fixture.rpc(self.state, self.lease, 'round-regated', **payload)

    def take_lease(self):
        self.lease = fixture.claim(self.root)
        self.addCleanup(fixture.release, self.root, self.lease)

    def test_regate_refuses_after_credit_incident_changes(self):
        self.take_lease()
        old_checkpoint = self.row['rounds']['credits'][0]['request']['checkpoint']
        self.assertEqual(old_checkpoint, '')
        fixture.rpc(self.state, self.lease, 'checkpoint', kind='nochange', inputs_sha256='c' * 64)
        changed = load(self.state, 7)
        self.assertTrue(changed['incident_sha256'])
        self.assertNotEqual(changed['incident_sha256'], old_checkpoint)
        payload = self.seal_fresh_evidence('incident-change-run')
        before = (self.state / 'pr-lifecycle-7.json').read_bytes()
        evidence = (self.state / 'evidence-7.md').read_bytes()
        identity = (self.state / 'evidence-7.md.identity.json').read_bytes()
        with self.assertRaises(ValueError) as error:
            self.regate(payload)
        self.assertEqual(str(error.exception), 'repair incident changed before re-gate')
        self.assertEqual((self.state / 'pr-lifecycle-7.json').read_bytes(), before)
        self.assertEqual((self.state / 'evidence-7.md').read_bytes(), evidence)
        self.assertEqual((self.state / 'evidence-7.md.identity.json').read_bytes(), identity)
        self.assertEqual(pending(load(self.state, 7))[0]['credit'], self.credit_id)
        self.assertFalse(load(self.state, 7).get('credit_regated'))

    def test_regate_refuses_unmatched_central_credit(self):
        self.take_lease()
        self.row['credit_regate'][0]['credit'] = 'unknown-credit-id'
        save(self.state / 'pr-lifecycle-7.json', self.row, durable=True)
        payload = self.seal_fresh_evidence('missing-credit-run')
        before = (self.state / 'pr-lifecycle-7.json').read_bytes()
        evidence = (self.state / 'evidence-7.md').read_bytes()
        identity = (self.state / 'evidence-7.md.identity.json').read_bytes()
        with self.assertRaises(ValueError) as error:
            self.regate(payload)
        self.assertEqual(
            str(error.exception), 'credit re-gate receipt has no matching repair credit')
        self.assertEqual((self.state / 'pr-lifecycle-7.json').read_bytes(), before)
        self.assertEqual((self.state / 'evidence-7.md').read_bytes(), evidence)
        self.assertEqual((self.state / 'evidence-7.md.identity.json').read_bytes(), identity)

    def test_legacy_pending_receipt_without_round_ledger_keeps_existing_gate(self):
        row = dict(stopped=False, incident_sha256='')
        require(self.state, 7, row, 'legacy-credit')
        payload = self.seal_fresh_evidence('legacy-fresh-run')
        result = completed(
            self.state, 7, row, payload, HeadObservation(7, 'a' * 40))
        self.assertFalse(pending(result))
        self.assertEqual(result['credit_regated'][0]['credit'], 'legacy-credit')


if __name__ == '__main__':
    unittest.main()
