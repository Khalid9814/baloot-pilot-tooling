"""Central origin gate and worker ingress regressions."""
import json
import base64
import hashlib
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

    def test_telegram_completion_cannot_overwrite_worker_recording_or_answer(self):
        request = self.owner.request()
        data = self.owner.bridge.load()
        question = data['questions'][request['id']]
        pending = {'raw': '{}', 'update_id': 19, 'callback_id': 'callback', 'answer': 'yes'}
        question.update(pending=pending)
        for status in ('worker-recording', 'answered'):
            with self.subTest(status=status):
                question['status'] = status
                self.owner.bridge.save(data)
                with patch.object(self.owner.bridge, 'acknowledge') as acknowledge, \
                        patch.object(self.owner.bridge, 'archive') as archive, \
                        patch.object(telegram, 'record') as record, \
                        patch.object(self.owner.bridge, 'save'), \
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

    def test_cli_default_origin_and_choices_are_behavioral(self):
        with patch.object(telegram.sys, 'argv', ['owner_telegram.py', 'ask', 'K', 'Approve?']):
            with patch.object(telegram, 'Bridge') as bridge:
                bridge.return_value.ask.return_value = {'id': 'qid', 'message_id': 3}
                self.assertEqual(telegram.main(), 0)
        self.assertEqual(bridge.call_args.kwargs['origin'], 'central')
        with patch.object(telegram.sys, 'argv',
                          ['owner_telegram.py', '--origin', 'invalid', 'ask', 'K', 'Approve?']):
            with patch.object(telegram, 'Bridge') as bridge:
                with self.assertRaises(SystemExit):
                    telegram.main()
        bridge.assert_not_called()

    def test_worker_origin_cli_refuses_every_command(self):
        for arguments in (['ask', 'K', 'Approve?'], ['poll', '--once'], ['mode', 'both']):
            with self.subTest(arguments=arguments):
                with patch.object(telegram.sys, 'argv',
                                  ['owner_telegram.py', '--origin', 'worker', *arguments]):
                    with patch.object(telegram, 'Bridge') as bridge:
                        self.assertEqual(telegram.main(), 1)
                bridge.assert_not_called()

    def _submit(self, payload, rows, questions, record_side_effect=None, require_side_effect=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': questions}))
            paths = (state_path, root / 'ledger', root / 'chain', root / 'plan')
            raw = json.dumps(payload).encode()
            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress.decision_inventory, 'read_worker_evidence',
                                 return_value={'chain_rows': rows, 'receipts': {}}), \
                    patch.object(ingress, 'require_owner', side_effect=require_side_effect) as require, \
                    patch.object(owner_record, 'record', side_effect=record_side_effect) as record:
                try:
                    result = ingress.submit(raw)
                except (ValueError, OSError) as error:
                    result = error
                quarantine = root / 'owner-worker-quarantine'
                files = {path.name: path.read_bytes() for path in quarantine.iterdir()} \
                    if quarantine.is_dir() and not quarantine.is_symlink() else {}
                return result, json.loads(state_path.read_text()), files, require, record, raw

    def test_evidence_binding_refusals_through_submit(self):
        payload, row = self._evidence_envelope()
        differs = 'worker envelope differs from validated worker answer'
        cases = [
            ('approval refusal', payload, [row], ValueError('owner approval refused'), 'owner approval refused'),
            ('wrong question marker', dict(payload, question_id='other'), [row], None, differs),
            ('same-length wrong marker', dict(payload, question_id='xyz'), [row], None, differs),
            ('stale head', dict(payload, source_head='c' * 64), [row], None, 'worker evidence source head differs'),
            ('no worker row', payload, [row[:5] + ['central']], None, 'worker evidence has no worker-origin row'),
            ('ambiguous duplicate rows', payload, [row, row], None, differs),
        ]
        for label, candidate, rows, refusal, message in cases:
            with self.subTest(case=label):
                result, _, _, require, record, _ = self._submit(
                    candidate, rows, {candidate['question_id']: {
                        'id': candidate['question_id'], 'key': 'K', 'question': 'Approve?', 'status': 'sent'}},
                    require_side_effect=refusal)
                self.assertIsInstance(result, ValueError)
                self.assertEqual(str(result), message)
                record.assert_not_called()
                if label == 'approval refusal':
                    require.assert_called_once()

    def test_submit_refuses_pending_shape_identity_and_digest_conflicts(self):
        payload, row = self._evidence_envelope()
        cases = [
            ('questions not an object', payload, [], ValueError),
            ('question missing', payload, {}, ValueError),
            ('key mismatch', payload, {'qid': {'id': 'qid', 'key': 'other',
                                               'question': 'Approve?', 'status': 'sent'}}, ValueError),
            ('question mismatch', payload, {'qid': {'id': 'qid', 'key': 'K',
                                                    'question': 'Different?', 'status': 'sent'}}, ValueError),
            ('conflicting digest', payload, {'qid': {'id': 'qid', 'key': 'K',
                'question': 'Approve?', 'status': 'worker-recording',
                'worker_answer_sha256': 'f' * 64}}, ValueError),
        ]
        for label, candidate, questions, expected in cases:
            with self.subTest(case=label):
                result, _, _, _, record, _ = self._submit(candidate, [row], questions)
                self.assertIsInstance(result, expected)
                record.assert_not_called()

    def test_submit_restores_sent_and_quarantines_record_collisions(self):
        payload, row = self._evidence_envelope()
        question = {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}
        result, state, _, _, record, _ = self._submit(
            payload, [row], {'qid': question}, ValueError('ledger write refused'))
        self.assertIsInstance(result, ValueError)
        self.assertEqual(state['questions']['qid']['status'], 'sent')
        self.assertNotIn('worker_answer_sha256', state['questions']['qid'])
        self.assertEqual(record.call_count, 1)
        result, _, files, _, _, raw = self._submit(
            payload, [row], {'qid': question}, ValueError('worker receipt identity collision'))
        self.assertRegex(str(result), 'quarantined')
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual(files, {digest + '.json': raw})

    def test_submit_quarantine_refuses_symlink_and_conflicting_target(self):
        payload, _ = self._evidence_envelope()
        raw = json.dumps(payload).encode()
        digest = hashlib.sha256(raw).hexdigest()
        for collision, message in (('symlink directory', 'symlinked worker quarantine directory'),
                                   ('different existing bytes', 'worker quarantine collision')):
            with self.subTest(collision=collision), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                state_path = root / 'owner-telegram-state.json'
                state_path.write_text(json.dumps({'questions': {'qid': {
                    'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'answered'}}}))
                quarantine = root / 'owner-worker-quarantine'
                if collision == 'symlink directory':
                    target = root / 'target'
                    target.mkdir()
                    quarantine.symlink_to(target, target_is_directory=True)
                else:
                    quarantine.mkdir()
                    (quarantine / (digest + '.json')).write_bytes(b'other')
                paths = (state_path, root / 'ledger', root / 'chain', root / 'plan')
                with patch.object(ingress, '_paths', return_value=paths), \
                        patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')):
                    with self.assertRaisesRegex(ValueError, '^' + message + '$'):
                        ingress.submit(raw)

    def test_pending_filters_non_string_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {
                'good': {'id': 'good', 'key': 'K', 'question': 'Approve?', 'status': 'sent'},
                'bad_id': {'id': 7, 'key': 'K', 'question': 'Approve?', 'status': 'sent'},
                'bad_key': {'id': 'bad', 'key': None, 'question': 'Approve?', 'status': 'sent'},
                'bad_question': {'id': 'bad2', 'key': 'K', 'question': [], 'status': 'sent'},
            }}))
            with patch.object(ingress, '_paths', return_value=(state_path, None, None, None)):
                self.assertEqual(ingress.pending(), [
                    {'question_id': 'good', 'key': 'K', 'question': 'Approve?'}])

    def test_main_refuses_unapproved_operation_and_bounds_submit_stdin(self):
        with self.assertRaisesRegex(ValueError, 'unapproved'):
            ingress.main(['owner-worker-delete'])
        stream = io.BytesIO(b'x' * (ingress.MAX_ENVELOPE_BYTES + 2))
        with patch.object(ingress.sys, 'stdin', type('Input', (), {'buffer': stream})()):
            with self.assertRaisesRegex(ValueError, 'byte limit'):
                ingress.main(['owner-worker-submit'])

    def test_worker_origin_records_six_column_digest_and_recovers_whole_row(self):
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
            block = f'- {stamp} OWNER chat K Question: «Approve?» Answer verbatim: «yes»'
            addition = block + '\n'
            line = before.count('\n') + 1
            previous = CHAIN.verify(chain_text, CHAIN.inventory(before, plan_value))
            pending = dict(before_length=len(before), before_sha256=CHAIN.digest(before),
                           after_sha256=CHAIN.digest(before + addition), addition=addition,
                           line=line, stamp=stamp, head=previous, block=block, origin='worker')
            owner_record._check_proposed(before, chain_text, plan_value, pending, addition=addition)
            ledger.write_text(before + addition)
            owner_record._finish(ledger, chain, plan, pending)
            rows = CHAIN.decode(chain.read_text())
            row = rows[-1]
            expected_head = hashlib.sha256((previous + block + '\0worker').encode()).hexdigest()
            self.assertEqual(len(row), 6)
            self.assertEqual(row[5], 'worker')
            self.assertEqual(row[3], expected_head)
            owner_record._finish(ledger, chain, plan, pending)
            self.assertEqual(CHAIN.decode(chain.read_text())[-1], row)

    def test_record_worker_marker_identity_is_idempotent_or_refused(self):
        marker = 'WORKER question_id=qid'
        cases = [
            ('valid exact row', 'worker', 'K', 'Approve?', 'yes', False),
            ('wrong origin', 'central', 'K', 'Approve?', 'yes', True),
            ('wrong key', 'worker', 'other', 'Approve?', 'yes', True),
            ('wrong question', 'worker', 'K', 'Different?', 'yes', True),
            ('wrong answer', 'worker', 'K', 'Approve?', 'no', True),
        ]
        for label, origin, key, question, answer, refuses in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                paths = owner_fixture.write(root)
                ledger = Path(paths['LEDGER'])
                chain = Path(paths['OWNER_CHAIN'])
                plan = Path(paths['OWNER_CHAIN_PLAN'])
                before = ledger.read_text()
                chain_text = chain.read_text()
                policy = json.loads(plan.read_text())
                stamp = '2026-11-27T00:00:00Z'
                block = (f'- {stamp} OWNER chat {key} {marker} Question: «{question}» '
                         f'Answer verbatim: «{answer}»')
                addition = block + '\n'
                line = before.count('\n') + 1
                head = CHAIN.verify(chain_text, CHAIN.inventory(before, policy))
                ledger.write_text(before + addition)
                expected = CHAIN.inventory(before + addition, policy)
                rows = CHAIN.append_one(chain_text, expected, line, stamp, expected_head=head,
                                        origin=origin)
                chain.write_text(CHAIN.encode(rows))
                arguments = (ledger, chain, plan, 'K', 'Approve?', 'yes')
                if refuses:
                    with self.assertRaisesRegex(ValueError, 'identity collision'):
                        owner_record.record(*arguments, marker=marker)
                else:
                    self.assertEqual(owner_record.record(*arguments, marker=marker)['line'], line)

    def test_record_refuses_invalid_and_unapproved_pending_origins(self):
        arguments = (self.owner.root / 'ledger', self.owner.root / 'chain.tsv',
                     self.owner.root / 'plan.json', 'K', 'Approve?', 'yes')
        with self.assertRaisesRegex(ValueError, 'invalid owner origin'):
            owner_record.record(*arguments, origin='remote')
        journal = Path(str(arguments[0]) + '.owner-record.pending.json')
        for origin, message in [('remote', 'invalid owner origin in pending journal'),
                                ('worker', 'validated rollout receipt')]:
            with self.subTest(origin=origin):
                journal.write_text(json.dumps({'origin': origin}))
                with self.assertRaisesRegex(ValueError, message):
                    owner_record.record(*arguments)
        self.assertTrue(journal.exists())

    def test_record_refuses_duplicate_worker_marker_rows(self):
        marker = 'WORKER question_id=qid'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = owner_fixture.write(root)
            ledger = Path(paths['LEDGER'])
            chain = Path(paths['OWNER_CHAIN'])
            plan = Path(paths['OWNER_CHAIN_PLAN'])
            before = ledger.read_text()
            chain_text = chain.read_text()
            policy = json.loads(plan.read_text())
            stamp = '2026-11-27T00:00:00Z'
            blocks = [
                f'- {stamp} OWNER chat K {marker} Question: «Approve?» Answer verbatim: «yes»',
                f'- 2026-11-27T00:01:00Z OWNER chat K {marker} Question: «Approve?» Answer verbatim: «yes»',
            ]
            ledger.write_text(before + '\n'.join(blocks) + '\n')
            expected = CHAIN.inventory(ledger.read_text(), policy)
            rows = CHAIN.decode(chain_text)
            previous = rows[-1][3]
            for offset, block in enumerate(blocks):
                line = before.count('\n') + 1 + offset
                stamp_value = block[2:22]
                rows = CHAIN.append_one(CHAIN.encode(rows), expected, line, stamp_value,
                                        expected_head=previous, origin='worker')
                previous = rows[-1][3]
            chain.write_text(CHAIN.encode(rows))
            with self.assertRaisesRegex(ValueError, 'identity collision'):
                owner_record.record(ledger, chain, plan, 'K', 'Approve?', 'yes', marker=marker)

    def test_finish_refuses_wrong_stored_worker_origin_row(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = owner_fixture.write(root)
            ledger = Path(paths['LEDGER'])
            chain = Path(paths['OWNER_CHAIN'])
            plan = Path(paths['OWNER_CHAIN_PLAN'])
            before = ledger.read_text()
            plan_value = json.loads(plan.read_text())
            rows = CHAIN.decode(chain.read_text())
            previous = rows[-1][3]
            stamp = '2026-11-27T00:00:00Z'
            block = f'- {stamp} OWNER chat K Question: «Approve?» Answer verbatim: «yes»'
            addition = block + '\n'
            line = before.count('\n') + 1
            ledger.write_text(before + addition)
            expected = CHAIN.inventory(ledger.read_text(), plan_value)
            bad_rows = CHAIN.append_one(CHAIN.encode(rows), expected, line, stamp,
                                        expected_head=previous, origin='central')
            chain.write_text(CHAIN.encode(bad_rows))
            pending = dict(before_length=len(before), before_sha256=CHAIN.digest(before),
                           after_sha256=CHAIN.digest(before + addition), addition=addition,
                           line=line, stamp=stamp, head=previous, block=block, origin='worker')
            with self.assertRaisesRegex(ValueError, 'stored row differs'):
                owner_record._finish(ledger, chain, plan, pending)

    def test_finish_refuses_duplicate_recovery_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = owner_fixture.write(root)
            ledger = Path(paths['LEDGER'])
            chain = Path(paths['OWNER_CHAIN'])
            plan = Path(paths['OWNER_CHAIN_PLAN'])
            before = ledger.read_text()
            chain_rows = CHAIN.decode(chain.read_text())
            plan_value = json.loads(plan.read_text())
            stamp = '2026-11-27T00:00:00Z'
            block = f'- {stamp} OWNER chat K Question: «Approve?» Answer verbatim: «yes»'
            addition = block + '\n'
            line = before.count('\n') + 1
            ledger.write_text(before + addition)
            expected = CHAIN.inventory(ledger.read_text(), plan_value)
            origin_blocks = [(row[1], json.loads(row[4]), row[5]) if len(row) == 6 else
                             (row[1], json.loads(row[4])) for row in chain_rows]
            origin_blocks.extend([(expected[-1][1], block, 'worker'),
                                  (expected[-1][1], block, 'worker')])
            chain.write_text(CHAIN.encode(CHAIN.chain_rows(origin_blocks)))
            pending = dict(before_length=len(before), before_sha256=CHAIN.digest(before),
                           after_sha256=CHAIN.digest(before + addition), addition=addition,
                           line=line, stamp=stamp, head=chain_rows[-1][3], block=block,
                           origin='worker')
            with self.assertRaisesRegex(ValueError, 'reserved span differs'):
                owner_record._finish(ledger, chain, plan, pending)


if __name__ == '__main__':
    unittest.main()
