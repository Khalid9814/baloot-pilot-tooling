"""Central origin gate and worker ingress regressions."""
import json
import base64
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
from sup.tests import owner_fixture
import owner_record
import owner_telegram as telegram
from plan_owner import CHAIN
from owner_worker import ingress


class WorkerIngress(unittest.TestCase):
    def setUp(self):
        self.owner = fixture.Telegram()
        self.owner.setUp()
        self.addCleanup(self.owner.doCleanups)

    def _evidence_envelope(self, key='K', question='Approve?', answer='yes', question_id='qid'):
        block = (f'- 2026-11-27T00:00:00Z OWNER chat {key} WORKER question_id={question_id} '
                 f'Question: «{question}» Answer verbatim: «{answer}»')
        row = ['1', '1-1', 'block-hash', 'a' * 64, json.dumps(block), 'worker']
        inventory = {'version': 1, 'generation': 'b' * 64, 'files': {}}
        sidecar = {}
        binding = {}
        payload = {
            'version': 1, 'question_id': question_id, 'key': key, 'question': question,
            'answer': answer, 'origin': 'worker', 'source_head': row[3],
            'evidence': {
                'inventory_b64': base64.b64encode(json.dumps(inventory).encode()).decode(),
                'sidecar_b64': base64.b64encode(json.dumps(sidecar).encode()).decode(),
                'binding_b64': base64.b64encode(json.dumps(binding).encode()).decode(),
            },
        }
        return payload, row

    def _mock_validated_worker_evidence(self, row):
        return patch.object(ingress.decision_inventory, 'read_worker_evidence',
                            return_value={'chain_rows': [row], 'receipts': {}})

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

    def test_evidence_binds_key_question_and_answer_to_worker_row(self):
        payload, row = self._evidence_envelope()
        raw = json.dumps(payload).encode()
        with self._mock_validated_worker_evidence(row), \
                patch.object(ingress, 'require_owner'):
            self.assertEqual(ingress._evidence(ingress.decode(raw), Path('/tmp')),
                             ('K', 'Approve?', 'yes'))
            for field, value in [('key', 'other'), ('question', 'Different?'), ('answer', 'no')]:
                changed = dict(payload, **{field: value})
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'differs'):
                    ingress._evidence(ingress.decode(json.dumps(changed).encode()), Path('/tmp'))

    def test_evidence_refuses_guillemets_inside_owner_fields(self):
        payload, row = self._evidence_envelope()
        for field, value in [('question', 'Approve « maybe?'), ('answer', 'yes » maybe')]:
            changed = dict(payload, **{field: value})
            block = (f'- 2026-11-27T00:00:00Z OWNER chat K WORKER question_id=qid '
                     f'Question: «{changed["question"]}» Answer verbatim: «{changed["answer"]}»')
            changed_row = list(row)
            changed_row[4] = json.dumps(block)
            with self.subTest(field=field), self._mock_validated_worker_evidence(changed_row), \
                    patch.object(ingress, 'require_owner'), \
                    self.assertRaisesRegex(ValueError, 'differs'):
                ingress._evidence(ingress.decode(json.dumps(changed).encode()), Path('/tmp'))

    def test_finish_refuses_a_stored_row_with_unexpected_origin(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = owner_fixture.write(root)
            ledger = Path(paths['LEDGER'])
            chain = Path(paths['OWNER_CHAIN'])
            plan = Path(paths['OWNER_CHAIN_PLAN'])
            before = ledger.read_text()
            chain_text = chain.read_text()
            plan_value = json.loads(plan.read_text())
            stamp = '2026-11-27T00:00:00Z'
            block = f'- {stamp} OWNER chat NEXT Question: «Authorize?» Answer verbatim: «yes»'
            addition = block + '\n'
            line = before.count('\n') + 1
            head = CHAIN.verify(chain_text, CHAIN.inventory(before, plan_value))
            pending = dict(before_length=len(before), before_sha256=CHAIN.digest(before),
                           after_sha256=CHAIN.digest(before + addition), addition=addition,
                           line=line, stamp=stamp, head=head, block=block, origin='central')
            ledger.write_text(before + addition)
            expected = CHAIN.inventory(before + addition, plan_value)
            rows = CHAIN.append_one(chain_text, expected, line, stamp,
                                    expected_head=head, origin='central')
            chain.write_text(CHAIN.encode(rows))
            ledger_before = ledger.read_bytes()
            chain_before = chain.read_bytes()
            with self.assertRaisesRegex(ValueError, 'stored row differs'):
                owner_record._finish(ledger, chain, plan, pending)
            self.assertEqual(ledger.read_bytes(), ledger_before)
            self.assertEqual(chain.read_bytes(), chain_before)

    def test_submit_runs_evidence_validation_and_records_only_bound_answer(self):
        payload, row = self._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {
                'qid': {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            paths = (state_path, root / 'ledger', root / 'chain', root / 'plan')
            with patch.object(ingress, '_paths', return_value=paths), \
                    self._mock_validated_worker_evidence(row), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', return_value={'line': 1}) as record:
                receipt = ingress.submit(json.dumps(payload).encode())
        self.assertEqual(receipt, {'line': 1})
        self.assertEqual(record.call_args.args[3:6], ('K', 'Approve?', 'yes'))

    def test_submit_refuses_when_evidence_call_is_needed(self):
        payload, row = self._evidence_envelope(answer='yes')
        payload['answer'] = 'no'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {
                'qid': {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            paths = (state_path, root / 'ledger', root / 'chain', root / 'plan')
            with patch.object(ingress, '_paths', return_value=paths), \
                    self._mock_validated_worker_evidence(row), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', return_value={'line': 1}) as record, \
                    patch.object(owner_record, 'atomic'):
                with self.assertRaisesRegex(ValueError, 'differs'):
                    ingress.submit(json.dumps(payload).encode())
        record.assert_not_called()

    def test_paths_use_bridge_state_root_and_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': directory,
                                         'BALOOT_STATE': '/wrong/state',
                                         'CODEX_TASKS': '/wrong/tasks'}):
                state, ledger, chain, plan = ingress._paths()
        self.assertEqual(state, Path(directory) / 'owner-telegram-state.json')
        self.assertEqual((ledger, chain, plan), (
            telegram.TASKS / 'claude-ledger.md', telegram.TASKS / 'owner-answers.chain.tsv',
            telegram.TASKS / 'master-plan-v53.json'))

    def test_pending_and_main_pending_fetch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {
                'qid': {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'},
                'done': {'id': 'done', 'key': 'D', 'question': 'Done?', 'status': 'answered'}}}))
            paths = (state_path, root / 'ledger', root / 'chain', root / 'plan')
            with patch.object(ingress, '_paths', return_value=paths):
                self.assertEqual(ingress.pending(), [
                    {'question_id': 'qid', 'key': 'K', 'question': 'Approve?'}])
                output = io.StringIO()
                with patch.object(ingress, 'pending', return_value=[{'question_id': 'qid'}]), \
                        patch.object(ingress.sys, 'stdout', output):
                    self.assertEqual(ingress.main(['owner-pending-fetch']), 0)
        self.assertEqual(json.loads(output.getvalue()), [{'question_id': 'qid'}])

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
                with patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')):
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
        pending = {'raw': '{}', 'update_id': 19, 'callback_id': 'callback', 'answer': 'yes'}
        question.update(pending=pending)
        with patch.object(self.owner.bridge, 'acknowledge') as acknowledge:
            with patch.object(self.owner.bridge, 'archive') as archive:
                with patch.object(telegram, 'record') as record:
                    with patch.object(self.owner.bridge, 'save'), \
                            patch.object(self.owner.bridge, 'audit'), \
                            patch.object(self.owner.bridge, 'complete'), \
                            patch.object(self.owner.bridge, 'notify'):
                        with self.assertRaisesRegex(telegram.Refused, 'already answered or recording'):
                            self.owner.bridge.finish(data, question)
        acknowledge.assert_not_called()
        archive.assert_not_called()
        record.assert_not_called()

    def test_worker_finish_refuses_before_acknowledging_or_archiving(self):
        self.owner.bridge.origin = 'worker'
        data = {'questions': {}}
        question = {'pending': {'raw': '{}', 'update_id': 1, 'callback_id': 'cb'}}
        with patch.object(self.owner.bridge, 'acknowledge') as acknowledge, \
                patch.object(self.owner.bridge, 'archive') as archive:
            with self.assertRaisesRegex(telegram.Refused, 'cannot acknowledge or archive'):
                self.owner.bridge.finish(data, question)
        acknowledge.assert_not_called()
        archive.assert_not_called()

    def test_central_finish_passes_origin_to_record(self):
        bridge = self.owner.bridge
        bridge.origin = 'central'
        data = {'questions': {}}
        pending = {'raw': '{}', 'update_id': 1, 'callback_id': 'cb', 'answer': 'yes'}
        question = {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'message_id': 3,
                    'chat_id': 4, 'question_sha256': 'a' * 64, 'pending': pending}
        with patch.object(bridge, 'load', return_value={'questions': {
                'qid': {'id': 'qid', 'status': 'recording'}}}), \
                patch.object(bridge, 'acknowledge'), patch.object(bridge, 'archive'), \
                patch.object(telegram, 'record', return_value={'line': 1}) as record, \
                patch.object(bridge, 'save'), patch.object(bridge, 'audit'), \
                patch.object(bridge, 'complete'), patch.object(bridge, 'notify'):
            bridge.finish(data, question)
        self.assertEqual(record.call_args.kwargs['origin'], 'central')

    def test_worker_origin_cli_is_poll_only(self):
        for arguments in (['ask', 'K', 'Approve?'], ['poll', '--once']):
            with self.subTest(arguments=arguments):
                with patch.object(telegram.sys, 'argv',
                                  ['owner_telegram.py', '--origin', 'worker', *arguments]):
                    with patch.object(telegram, 'Bridge') as bridge:
                        self.assertEqual(telegram.main(), 1)
                bridge.assert_not_called()


if __name__ == '__main__':
    unittest.main()
