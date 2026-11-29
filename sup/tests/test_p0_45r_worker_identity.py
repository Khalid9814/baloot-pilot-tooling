"""Storage-key identity, receipt reconciliation, and quarantine bounds."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import owner_fixture
from sup.tests.test_p0_45r_worker_ingress import _append_mock_worker_record, WorkerIngress
import owner_record
from owner_worker import ingress
from plan_owner import CHAIN


class WorkerIdentity(unittest.TestCase):
    def _fixture(self, root, status='answered', answer='central',
                 marker='TELEGRAM update_id=91 message_id=7'):
        paths = owner_fixture.write(root)
        ledger = Path(paths['LEDGER'])
        chain = Path(paths['OWNER_CHAIN'])
        plan = Path(paths['OWNER_CHAIN_PLAN'])
        key = 'K'
        question = 'Approve?'
        stamp = '2026-11-28T00:00:00Z'
        receipt = owner_record.record(
            ledger, chain, plan, key, question, answer,
            marker=marker, origin='central', timestamp=stamp)
        state_path = Path(root) / 'owner-telegram-state.json'
        state = {'questions': {'attempt:2': {
            'id': 'qid', 'key': key, 'question': question, 'status': status,
            'receipt': receipt}}}
        state_path.write_text(json.dumps(state))
        return (state_path, ledger, chain, plan), receipt, stamp

    @staticmethod
    def _envelope(answer='worker'):
        return {
            'version': 1,
            'storage_key': 'attempt:2',
            'question_id': 'qid',
            'key': 'K',
            'question': 'Approve?',
            'answer': answer,
            'origin': 'worker',
            'source_head': 'a' * 64,
            'evidence': {
                'inventory_b64': 'eA==',
                'sidecar_b64': 'eA==',
                'binding_b64': 'eA==',
            },
        }

    @staticmethod
    def _append_worker_row(paths, marker, answer='worker', owner_key='K'):
        _, ledger, chain, plan = paths
        stamp = '2026-11-28T00:01:00Z'
        block = ('- ' + stamp + ' OWNER chat ' + owner_key + ' ' + marker
                 + ' Question: «Approve?» Answer verbatim: «' + answer + '»')
        line = ledger.read_text().count('\n') + 1
        ledger.write_text(ledger.read_text() + block + '\n')
        expected = CHAIN.inventory(ledger.read_text(), json.loads(plan.read_text()))
        head = CHAIN.decode(chain.read_text())[-1][3]
        rows = CHAIN.append_one(chain.read_text(), expected, line, stamp,
                                expected_head=head, origin='worker')
        chain.write_text(CHAIN.encode(rows))
        return owner_record.receipt(line, block)

    def test_pending_uses_storage_keys_for_renewed_attempts(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'owner-telegram-state.json'
            state.write_text(json.dumps({'questions': {
                'old': {'id': 'qid', 'key': 'K', 'question': 'Old?', 'status': 'answered'},
                'attempt:2': {'id': 'qid', 'key': 'K', 'question': 'New?', 'status': 'sent'},
                '': {'id': 'empty', 'key': 'K', 'question': 'Empty?', 'status': 'sent'},
                'x' * 513: {'id': 'large', 'key': 'K', 'question': 'Large?', 'status': 'sent'},
                'invalid': None,
            }}))
            with patch.object(ingress, '_paths', return_value=(state, None, None, None)):
                self.assertEqual(ingress.pending(), [{
                    'storage_key': 'attempt:2', 'question_id': 'qid',
                    'key': 'K', 'question': 'New?'}])

    def test_envelope_schema_requires_storage_key(self):
        for value in (None, '', 'x' * 513, 'bad\x00key'):
            payload = self._envelope()
            if value is None:
                payload.pop('storage_key')
            else:
                payload['storage_key'] = value
            with self.subTest(value=value), self.assertRaises(ValueError) as error:
                ingress.decode(json.dumps(payload).encode())
            self.assertEqual(str(error.exception), 'worker envelope schema refused')

    def test_submit_targets_renewed_attempt_by_storage_key(self):
        payload = self._envelope()
        raw = json.dumps(payload).encode()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = owner_fixture.write(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {
                'old': {'id': 'qid', 'key': 'K', 'question': 'Old?', 'status': 'answered'},
                'attempt:2': {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            full_paths = (state_path, Path(paths['LEDGER']), Path(paths['OWNER_CHAIN']),
                          Path(paths['OWNER_CHAIN_PLAN']))

            def append_worker(*args, **kwargs):
                ledger, chain, plan = map(Path, args[:3])
                line = ledger.read_text().count('\n') + 1
                stamp = '2026-11-28T00:01:00Z'
                block = ('- ' + stamp + ' OWNER chat K WORKER question_id=qid storage_key=attempt:2 '
                         'Question: «Approve?» Answer verbatim: «worker»')
                ledger.write_text(ledger.read_text() + block + '\n')
                expected = CHAIN.inventory(ledger.read_text(), json.loads(plan.read_text()))
                head = CHAIN.decode(chain.read_text())[-1][3]
                rows = CHAIN.append_one(chain.read_text(), expected, line, stamp,
                                        expected_head=head, origin='worker')
                chain.write_text(CHAIN.encode(rows))
                return owner_record.receipt(line, block)

            with patch.object(ingress, '_paths', return_value=full_paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')), \
                    patch.object(owner_record, 'record', side_effect=append_worker):
                result = ingress.submit(raw)
        self.assertEqual(result['storage_key'], 'attempt:2')
        self.assertEqual(result['question_id'], 'qid')
        self.assertEqual(result['answer_sha256'], hashlib.sha256(b'worker').hexdigest())

    def test_submit_refuses_selected_row_id_mismatch_exactly(self):
        payload = self._envelope()
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'owner-telegram-state.json'
            state.write_text(json.dumps({'questions': {'attempt:2': {
                'id': 'different', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            with patch.object(ingress, '_paths', return_value=(state, None, None, None)), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')):
                with self.assertRaises(ValueError) as error:
                    ingress.submit(json.dumps(payload).encode())
        self.assertEqual(str(error.exception), 'worker response differs from pending central request')

    def test_submit_refuses_selected_row_content_mismatch_exactly(self):
        payload = self._envelope()
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'owner-telegram-state.json'
            state.write_text(json.dumps({'questions': {'attempt:2': {
                'id': 'qid', 'key': 'other', 'question': 'Approve?', 'status': 'sent'}}}))
            with patch.object(ingress, '_paths', return_value=(state, None, None, None)), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')):
                with self.assertRaises(ValueError) as error:
                    ingress.submit(json.dumps(payload).encode())
        self.assertEqual(str(error.exception), 'worker response differs from pending central request')

    def test_submit_refuses_non_dict_and_recording_status_exactly(self):
        for row, message in ((None, 'worker response is not for one pending central request'),
                             ({'id': 'qid', 'key': 'K', 'question': 'Approve?',
                               'status': 'recording'},
                              'worker response is not for one pending central request')):
            with self.subTest(row=row), tempfile.TemporaryDirectory() as directory:
                state = Path(directory) / 'owner-telegram-state.json'
                state.write_text(json.dumps({'questions': {'attempt:2': row}}))
                with patch.object(ingress, '_paths', return_value=(state, None, None, None)), \
                        patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')):
                    with self.assertRaises(ValueError) as error:
                        ingress.submit(json.dumps(self._envelope()).encode())
                self.assertEqual(str(error.exception), message)

    def test_submit_binds_evidence_to_selected_storage_key(self):
        payload, row = WorkerIngress._evidence_envelope()
        payload['storage_key'] = 'attempt:2'
        row[4] = row[4].replace('storage_key=qid', 'storage_key=attempt:2')
        payload['source_head'] = row[3]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = owner_fixture.write(root)
            state = root / 'owner-telegram-state.json'
            state.write_text(json.dumps({'questions': {'attempt:2': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            paths = (state, Path(files['LEDGER']), Path(files['OWNER_CHAIN']),
                     Path(files['OWNER_CHAIN_PLAN']))
            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress.decision_inventory, 'read_worker_evidence',
                                 return_value={'chain_rows': [row], 'receipts': {}}), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=_append_mock_worker_record) as record:
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual(record.call_args.kwargs['marker'],
                         'WORKER question_id=qid storage_key=attempt:2')

    def test_submit_returns_exact_shared_receipt_shape(self):
        payload = self._envelope()
        raw = json.dumps(payload).encode()
        block = ('- 2026-11-28T00:01:00Z OWNER chat K WORKER question_id=qid '
                 'storage_key=attempt:2 Question: «Approve?» Answer verbatim: «worker»')
        receipt = owner_record.receipt(15, block)
        result = ingress.build_receipt(payload, raw, receipt, 'b' * 64)
        self.assertEqual(result, {
            'line': 15,
            'timestamp': '2026-11-28T00:01:00Z',
            'reference': 'ledger:2026-11-28T00:01:00Z#L15',
            'block': block,
            'storage_key': 'attempt:2',
            'question_id': 'qid',
            'envelope_sha256': hashlib.sha256(raw).hexdigest(),
            'answer_sha256': hashlib.sha256(b'worker').hexdigest(),
            'block_sha256': hashlib.sha256(block.encode()).hexdigest(),
            'chain_sha256': 'b' * 64,
        })

    def test_reconcile_returns_receipt_for_proven_central_row(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, receipt, _ = self._fixture(Path(directory))
            raw = json.dumps(self._envelope()).encode()
            with patch.object(ingress, '_paths', return_value=paths):
                result = ingress.reconcile(raw)
            rows = CHAIN.decode(paths[2].read_text())
        self.assertEqual(result, {
            'line': receipt['line'],
            'timestamp': receipt['timestamp'],
            'reference': receipt['reference'],
            'block': receipt['block'],
            'storage_key': 'attempt:2',
            'question_id': 'qid',
            'envelope_sha256': hashlib.sha256(raw).hexdigest(),
            'answer_sha256': hashlib.sha256(b'central').hexdigest(),
            'block_sha256': hashlib.sha256(receipt['block'].encode()).hexdigest(),
            'chain_sha256': rows[-1][3],
        })

    def test_reconcile_returns_receipt_for_proven_worker_row_with_other_answer(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, stamp = self._fixture(Path(directory), status='worker-recording')
            ledger, chain, plan = paths[1:]
            block = ('- ' + stamp + ' OWNER chat K WORKER question_id=qid storage_key=attempt:2 '
                     'Question: «Approve?» Answer verbatim: «other»')
            line = ledger.read_text().count('\n') + 1
            ledger.write_text(ledger.read_text() + block + '\n')
            expected = CHAIN.inventory(ledger.read_text(), json.loads(plan.read_text()))
            head = CHAIN.decode(chain.read_text())[-1][3]
            rows = CHAIN.append_one(chain.read_text(), expected, line, stamp,
                                    expected_head=head, origin='worker')
            chain.write_text(CHAIN.encode(rows))
            state = json.loads(paths[0].read_text())
            state['questions']['attempt:2'].update(status='answered', receipt=owner_record.receipt(line, block))
            paths[0].write_text(json.dumps(state))
            raw = json.dumps(self._envelope()).encode()
            with patch.object(ingress, '_paths', return_value=paths):
                result = ingress.reconcile(raw)
        self.assertEqual(result, {
            'line': line,
            'timestamp': stamp,
            'reference': 'ledger:' + stamp + '#L' + str(line),
            'block': block,
            'storage_key': 'attempt:2',
            'question_id': 'qid',
            'envelope_sha256': hashlib.sha256(raw).hexdigest(),
            'answer_sha256': hashlib.sha256(b'other').hexdigest(),
            'block_sha256': hashlib.sha256(block.encode()).hexdigest(),
            'chain_sha256': rows[-1][3],
        })

    def test_reconcile_rejects_worker_row_with_unbound_owner_header(self):
        cases = (
            ('different_key', 'WORKER question_id=qid storage_key=attempt:2',
             'worker', 'OTHER'),
            ('marker_in_answer', 'WORKER question_id=other storage_key=other',
             'prefix WORKER question_id=qid storage_key=attempt:2 suffix', 'K'),
        )
        for name, header_marker, answer, owner_key in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as directory:
                paths, _, _ = self._fixture(Path(directory))
                receipt = self._append_worker_row(
                    paths, header_marker, answer=answer, owner_key=owner_key)
                state = json.loads(paths[0].read_text())
                state['questions']['attempt:2'].update(status='answered', receipt=receipt)
                paths[0].write_text(json.dumps(state))
                with patch.object(ingress, '_paths', return_value=paths):
                    with self.assertRaises(ValueError) as error:
                        ingress.reconcile(json.dumps(self._envelope()).encode())
                self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')

    def test_reconcile_rejects_each_unproved_receipt_branch(self):
        for change in ('missing_key', 'wrong_line', 'wrong_timestamp', 'wrong_block',
                       'wrong_storage_key', 'missing_receipt', 'worker_recording', 'verify_error', 'two_rows',
                       'wrong_marker'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                marker = '' if change == 'wrong_marker' else 'TELEGRAM update_id=91 message_id=7'
                paths, _, _ = self._fixture(Path(directory), marker=marker)
                state = json.loads(paths[0].read_text())
                row = state['questions']['attempt:2']
                if change == 'missing_key':
                    del state['questions']['attempt:2']
                    state['questions']['other'] = row
                elif change == 'wrong_line':
                    row['receipt']['line'] += 1
                elif change == 'wrong_timestamp':
                    row['receipt']['timestamp'] = '2026-11-28T00:02:00Z'
                elif change == 'wrong_block':
                    row['receipt']['block'] += ' changed'
                elif change == 'wrong_storage_key':
                    del state['questions']['attempt:2']
                    state['questions']['other'] = row
                elif change == 'missing_receipt':
                    del row['receipt']
                elif change == 'worker_recording':
                    row['status'] = 'worker-recording'
                paths[0].write_text(json.dumps(state))
                verify_patch = patch.object(CHAIN, 'verify', side_effect=ValueError('raw chain detail'))
                if change != 'verify_error':
                    verify_patch = patch.object(CHAIN, 'verify', wraps=CHAIN.verify)
                decode = CHAIN.decode
                decode_patch = patch.object(CHAIN, 'decode', wraps=decode)
                if change == 'two_rows':
                    calls = []

                    def duplicate_after_verify(text):
                        rows = decode(text)
                        calls.append(rows)
                        return rows + [rows[-1]] if len(calls) >= 2 else rows

                    decode_patch = patch.object(CHAIN, 'decode', side_effect=duplicate_after_verify)
                with patch.object(ingress, '_paths', return_value=paths), \
                        patch.object(ingress, '_evidence') as evidence, verify_patch, decode_patch:
                    with self.assertRaises(ValueError) as error:
                        ingress.reconcile(json.dumps(self._envelope()).encode())
                self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')
                evidence.assert_not_called()

    def test_reconcile_rejects_worker_row_with_wrong_marker(self):
        markers = (
            'WORKER question_id=other storage_key=attempt:2',
            'WORKER question_id=qid storage_key=other',
        )
        for marker in markers:
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as directory:
                paths, _, _ = self._fixture(Path(directory))
                receipt = self._append_worker_row(paths, marker)
                state = json.loads(paths[0].read_text())
                state['questions']['attempt:2'].update(status='answered', receipt=receipt)
                paths[0].write_text(json.dumps(state))
                with patch.object(ingress, '_paths', return_value=paths):
                    with self.assertRaises(ValueError) as error:
                        ingress.reconcile(json.dumps(self._envelope()).encode())
                self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')

    def test_reconcile_binds_envelope_fields_to_state_row(self):
        cases = (
            ('question_id', 'other'),
            ('key', 'other'),
            ('question', 'Different?'),
        )
        for field, value in cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                paths, _, _ = self._fixture(Path(directory))
                envelope = self._envelope()
                envelope[field] = value
                with patch.object(ingress, '_paths', return_value=paths):
                    with self.assertRaises(ValueError) as error:
                        ingress.reconcile(json.dumps(envelope).encode())
                self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')

    def test_reconcile_binds_chain_question_to_state_row(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, _ = self._fixture(Path(directory))
            state = json.loads(paths[0].read_text())
            state['questions']['attempt:2']['question'] = 'Different?'
            paths[0].write_text(json.dumps(state))
            envelope = self._envelope()
            envelope['question'] = 'Different?'
            with patch.object(ingress, '_paths', return_value=paths):
                with self.assertRaises(ValueError) as error:
                    ingress.reconcile(json.dumps(envelope).encode())
        self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')

    def test_reconcile_checks_line_before_receipt_field_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, _ = self._fixture(Path(directory))
            state = json.loads(paths[0].read_text())
            state['questions']['attempt:2']['receipt']['line'] += 1
            paths[0].write_text(json.dumps(state))
            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(owner_record, 'receipt', wraps=owner_record.receipt) as receipt:
                with self.assertRaises(ValueError) as error:
                    ingress.reconcile(json.dumps(self._envelope()).encode())
        self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')
        receipt.assert_not_called()

    def test_submit_rejects_unmatched_record_receipt_against_real_chain(self):
        for mismatch in ('absent_line', 'different_block'):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                paths, _, _ = self._fixture(root, status='sent')
                state_path, ledger, chain, plan = paths
                state_path.write_text(json.dumps({'questions': {'attempt:2': {
                    'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
                writer = owner_record.record

                def write_real_row(*args, **kwargs):
                    kwargs.pop('origin', None)
                    receipt = writer(*args, **kwargs)
                    if mismatch == 'absent_line':
                        receipt['line'] += 1
                    else:
                        receipt['block'] += ' changed'
                    return receipt

                payload = json.dumps(self._envelope()).encode()
                with patch.object(ingress, '_paths', return_value=paths), \
                        patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')), \
                        patch.object(ingress.owner_record, 'record', side_effect=write_real_row):
                    with self.assertRaises(ValueError) as error:
                        ingress.submit(payload)
                self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')
                saved = json.loads(state_path.read_text())
                self.assertEqual(saved['questions']['attempt:2']['status'], 'answered')

    def test_submit_rejects_duplicate_matching_chain_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, _ = self._fixture(Path(directory), status='sent')
            state_path, _, chain, _ = paths
            state_path.write_text(json.dumps({'questions': {'attempt:2': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            writer = owner_record.record
            decoder = CHAIN.decode
            record_completed = False

            def write_real_row(*args, **kwargs):
                nonlocal record_completed
                kwargs.pop('origin', None)
                receipt = writer(*args, **kwargs)
                record_completed = True
                return receipt

            def duplicate_after_record(text):
                rows = decoder(text)
                return rows + [rows[-1]] if record_completed else rows

            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')), \
                    patch.object(ingress.owner_record, 'record', side_effect=write_real_row), \
                    patch.object(CHAIN, 'decode', side_effect=duplicate_after_record):
                with self.assertRaises(ValueError) as error:
                    ingress.submit(json.dumps(self._envelope()).encode())
        self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')

    def test_reconcile_is_read_only_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, _ = self._fixture(Path(directory))
            before = [path.read_bytes() for path in paths]
            with patch.object(ingress, '_paths', return_value=paths):
                ingress.reconcile(json.dumps(self._envelope()).encode())
            self.assertEqual([path.read_bytes() for path in paths], before)

    def test_reconcile_refuses_state_change_between_snapshots(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, _, _ = self._fixture(Path(directory))
            state_path = paths[0]
            before = [path.read_bytes() for path in paths]
            receipt = owner_record.receipt

            def change_state_after_receipt(*args, **kwargs):
                result = receipt(*args, **kwargs)
                with state_path.open('ab') as stream:
                    stream.write(b' ')
                return result

            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(owner_record, 'receipt', side_effect=change_state_after_receipt):
                with self.assertRaises(ValueError) as error:
                    ingress.reconcile(json.dumps(self._envelope()).encode())
            after = [path.read_bytes() for path in paths]
        self.assertEqual(str(error.exception), 'worker receipt reconciliation failed')
        self.assertEqual(after, [before[0] + b' ', *before[1:]])

    def test_quarantine_rejects_symlink_and_nonregular_entries_exactly(self):
        for kind, message in (('symlink', 'worker quarantine entry is not a regular file'),
                              ('directory', 'worker quarantine entry is not a regular file')):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                quarantine = root / 'owner-worker-quarantine'
                quarantine.mkdir()
                child = root / 'target'
                if kind == 'symlink':
                    child.write_bytes(b'x')
                    (quarantine / 'link').symlink_to(child)
                else:
                    (quarantine / 'nested').mkdir()
                with self.assertRaises(ValueError) as error:
                    ingress._quarantine(root, b'new')
                self.assertEqual(str(error.exception), message)

    def test_quarantine_entry_limit_refuses_new_digest_exactly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            quarantine = root / 'owner-worker-quarantine'
            quarantine.mkdir()
            for index in range(128):
                (quarantine / ('%03d.json' % index)).write_bytes(b'x')
            with self.assertRaises(ValueError) as error:
                ingress._quarantine(root, b'new')
        self.assertEqual(str(error.exception), 'worker quarantine entry limit exceeded')

    def test_quarantine_byte_limit_refuses_new_digest_exactly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            quarantine = root / 'owner-worker-quarantine'
            quarantine.mkdir()
            (quarantine / 'large.json').write_bytes(b'x' * (64 * 1024 * 1024))
            with self.assertRaises(ValueError) as error:
                ingress._quarantine(root, b'new')
        self.assertEqual(str(error.exception), 'worker quarantine byte limit exceeded')

    def test_quarantine_byte_limit_allows_exact_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            quarantine = root / 'owner-worker-quarantine'
            quarantine.mkdir()
            raw = b'new'
            existing = quarantine / 'large.json'
            with existing.open('wb') as stream:
                stream.truncate(64 * 1024 * 1024 - len(raw))
            ingress._quarantine(root, raw)
            total = sum(path.stat().st_size for path in quarantine.iterdir())
        self.assertEqual(total, 64 * 1024 * 1024)

    def test_quarantine_exact_duplicate_succeeds_at_capacity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            quarantine = root / 'owner-worker-quarantine'
            quarantine.mkdir()
            raw = b'existing'
            name = hashlib.sha256(raw).hexdigest() + '.json'
            (quarantine / name).write_bytes(raw)
            for index in range(127):
                (quarantine / ('%03d.json' % index)).write_bytes(b'x')
            ingress._quarantine(root, raw)
            self.assertEqual(len(list(quarantine.iterdir())), 128)

    def test_resubmit_at_full_quarantine_refuses_generically_then_reconcile_returns_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            paths, receipt, _ = self._fixture(Path(directory))
            raw = json.dumps(self._envelope()).encode()
            quarantine = paths[0].parent / 'owner-worker-quarantine'
            quarantine.mkdir()
            for index in range(128):
                (quarantine / ('%03d.json' % index)).write_bytes(b'x')
            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'worker')):
                with self.assertRaises(ValueError) as error:
                    ingress.submit(raw)
                self.assertEqual(str(error.exception), 'worker quarantine entry limit exceeded')
                result = ingress.reconcile(raw)
        self.assertEqual(result['line'], receipt['line'])
        self.assertEqual(result['storage_key'], 'attempt:2')

    def test_quarantine_does_not_reacquire_owner_lock(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lock_path = root / '.owner-telegram.lock'
            script = "\n".join((
                'import sys',
                'from pathlib import Path',
                'sys.path.insert(0, %r)' % str(Path(__file__).resolve().parents[2]),
                'from sup.owner_worker import ingress',
                'ingress._quarantine(Path(sys.argv[1]), b"child")',
            ))
            with lock_path.open('w') as lock:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
                result = subprocess.run([sys.executable, '-B', '-c', script, directory],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        check=False, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr.decode())


if __name__ == '__main__':
    unittest.main()
