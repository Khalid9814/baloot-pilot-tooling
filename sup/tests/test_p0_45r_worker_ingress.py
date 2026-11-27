"""Central origin gate and worker ingress regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
import owner_record
import owner_telegram as telegram
from plan_owner import CHAIN
from owner_worker import ingress


class WorkerIngress(unittest.TestCase):
    def setUp(self):
        self.owner = fixture.Telegram()
        self.owner.setUp()
        self.addCleanup(self.owner.doCleanups)

    def test_origin_gate_refuses_worker_and_keeps_central_legacy_before_receipt(self):
        arguments = (self.owner.root/'ledger', self.owner.root/'chain.tsv',
                     self.owner.root/'plan.json', 'CENTRAL', 'Central question?', 'yes')
        with self.assertRaisesRegex(ValueError, 'validated rollout receipt'):
            owner_record.record(*arguments, origin='worker')
        owner_record.record(*arguments, origin='central')
        rows = CHAIN.decode((self.owner.root/'chain.tsv').read_text())
        self.assertEqual(len(rows[-1]), 5)

    def test_origin_journal_recovery_preserves_legacy_rows(self):
        original = owner_record.atomic

        def fail_chain(path, raw):
            if Path(path) == self.owner.root/'chain.tsv':
                raise OSError('injected chain interruption')
            return original(path, raw)

        arguments = (self.owner.root/'ledger', self.owner.root/'chain.tsv',
                     self.owner.root/'plan.json', 'CENTRAL', 'Central question?', 'yes')
        with patch.object(owner_record, 'atomic', side_effect=fail_chain):
            with self.assertRaises(OSError):
                owner_record.record(*arguments, origin='central')
        journal = self.owner.root/'ledger.owner-record.pending.json'
        self.assertEqual(json.loads(journal.read_text())['origin'], 'central')
        owner_record.record(*arguments)
        rows = CHAIN.decode((self.owner.root/'chain.tsv').read_text())
        self.assertEqual(len(rows[-1]), 5)

    def test_envelope_rejects_missing_evidence_duplicate_keys_and_oversize(self):
        valid = {
            'version': 1,
            'question_id': 'qid',
            'key': 'K',
            'question': 'Approve?',
            'answer': 'yes',
            'origin': 'worker',
            'source_head': 'a' * 64,
            'evidence': {'inventory_b64': 'eA==', 'sidecar_b64': 'eA==', 'binding_b64': 'eA=='},
        }
        self.assertEqual(ingress.decode(json.dumps(valid).encode()), valid)
        missing = dict(valid, evidence={'inventory_b64': 'eA=='})
        with self.assertRaisesRegex(ValueError, 'schema refused'):
            ingress.decode(json.dumps(missing).encode())
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            ingress.decode(b'{"version":1,"version":1}')
        with self.assertRaisesRegex(ValueError, 'byte limit'):
            ingress.decode(b' ' * (ingress.MAX_ENVELOPE_BYTES + 1))

    def test_first_answer_wins_quarantines_duplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory)/'owner-telegram-state.json'
            question = {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}
            state_path.write_text(json.dumps({'questions': {'qid': question}}))
            payload = {
                'version': 1, 'question_id': 'qid', 'key': 'K', 'question': 'Approve?',
                'answer': 'yes', 'origin': 'worker', 'source_head': 'a' * 64,
                'evidence': {'inventory_b64': 'eA==', 'sidecar_b64': 'eA==', 'binding_b64': 'eA=='},
            }
            raw = json.dumps(payload).encode()
            paths = (state_path, Path(directory)/'ledger', Path(directory)/'chain',
                     Path(directory)/'plan')
            with patch.object(ingress, '_paths', return_value=paths):
                with patch.object(ingress, '_evidence'):
                    with patch.object(owner_record, 'record', return_value={'line': 1}):
                        ingress.submit(raw)
                        with self.assertRaisesRegex(ValueError, 'quarantined'):
                            ingress.submit(raw)
            quarantine = Path(directory)/'owner-worker-quarantine'
            self.assertEqual(len(list(quarantine.iterdir())), 1)

    def test_telegram_completion_cannot_overwrite_worker_recording(self):
        request = self.owner.request()
        data = self.owner.bridge.load()
        question = data['questions'][request['id']]
        question['status'] = 'worker-recording'
        self.owner.bridge.save(data)
        pending = {'raw': '{}', 'update_id': 19, 'callback_id': 'callback'}
        question.update(pending=pending)
        with patch.object(self.owner.bridge, 'acknowledge') as acknowledge:
            with patch.object(self.owner.bridge, 'archive') as archive:
                with patch.object(telegram, 'record') as record:
                    with self.assertRaisesRegex(telegram.Refused, 'already answered or recording'):
                        self.owner.bridge.finish(data, question)
        acknowledge.assert_not_called()
        archive.assert_not_called()
        record.assert_not_called()

    def test_worker_origin_cli_is_poll_only(self):
        with patch.object(telegram.sys, 'argv',
                          ['owner_telegram.py', '--origin', 'worker', 'ask', 'K', 'Approve?']):
            with patch.object(telegram, 'Bridge') as bridge:
                self.assertEqual(telegram.main(), 1)
        bridge.assert_not_called()


if __name__ == '__main__':
    unittest.main()
