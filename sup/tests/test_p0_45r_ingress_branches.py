"""Behavioral boundaries for worker ingress and owner transaction recovery."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests.support.p044_owner_evidence import prepare_owner_evidence
from sup.tests import owner_fixture
from sup.tests.test_p0_45r_worker_ingress import (
    WorkerIngress, _append_mock_worker_record, _owner_files)
import decision_inventory
import owner_record
import owner_telegram as telegram
from owner_channel import require as require_owner
from owner_worker import ingress
from plan_owner import CHAIN
import sync_dispatch


class IngressBranchTests(unittest.TestCase):
    def payload(self, **changes):
        value, _ = WorkerIngress._evidence_envelope()
        value.update(changes)
        return value

    def pending_state(self, root):
        state = root / 'owner-telegram-state.json'
        questions = {'qid': {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}
        state.write_text(json.dumps({'questions': questions}))
        return state, (state, root / 'ledger', root / 'chain', root / 'plan')

    def test_schema_and_envelope_boundaries(self):
        cases = [
            ('top extra', self.payload(extra=True)),
            ('evidence extra', self.payload(evidence=dict(
                self.payload()['evidence'], extra='x'))),
            ('version', self.payload(version=2)),
            ('origin', self.payload(origin='central')),
            ('question id over', self.payload(question_id='q' * 129)),
            ('key over', self.payload(key='k' * 513)),
            ('question over', self.payload(question='q' * 12001)),
            ('answer over', self.payload(answer='a' * 12001)),
            ('question id empty', self.payload(question_id='')),
            ('key empty', self.payload(key='')),
            ('missing evidence', self.payload(evidence={'inventory_b64': 'eA=='})),
        ]
        for label, value in cases:
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, '^worker envelope schema refused$'):
                    ingress.decode(json.dumps(value).encode())

        raw = json.dumps(self.payload(), separators=(',', ':')).encode()
        exact = raw + b' ' * (ingress.MAX_ENVELOPE_BYTES - len(raw))
        self.assertEqual(len(ingress.decode(exact)['question_id']), 3)
        with self.assertRaisesRegex(ValueError, '^worker envelope exceeds byte limit$'):
            ingress.decode(exact + b' ')
        valid = self.payload()
        self.assertEqual(ingress.decode(json.dumps(valid).encode()), valid)
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            ingress.decode(b'{"version":1,"version":1}')
        with self.assertRaisesRegex(ValueError, 'byte limit'):
            ingress.decode(b' ' * (ingress.MAX_ENVELOPE_BYTES + 1))

    def test_submit_requires_one_exact_pending_question(self):
        cases = [({'first': {'id': 'qid', 'key': 'K', 'question': 'Approve?',
                             'status': 'answered'},
                  'second': {'id': 'qid', 'key': 'K', 'question': 'Approve?',
                             'status': 'sent'}}, 'duplicate'),
                 ({'first': {'id': 'qid', 'key': 'K', 'question': 'Approve?',
                             'status': 'sent'},
                  'second': {'id': 'qid', 'key': 'K', 'question': 'Approve?',
                             'status': 'sent'}}, 'both pending'),
                 ({'different': {'id': 'other-id', 'key': 'K', 'question': 'Approve?',
                                 'status': 'sent'}}, 'different id')]
        for questions, label in cases:
            with self.subTest(case=label):
                payload, row = WorkerIngress._evidence_envelope()
                result, state, files, _, record, _ = WorkerIngress._submit(
                    self, payload, [row], questions)
                self.assertIsInstance(result, ValueError)
                self.assertEqual(str(result),
                                 'worker response is not for one pending central request')
                self.assertEqual(state['questions'], questions)
                self.assertEqual(files, {})
                record.assert_not_called()
        payload, row = WorkerIngress._evidence_envelope()
        question = {'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}
        result, state, files, _, _, _ = WorkerIngress._submit(
            self, payload, [row], {'qid': question},
            record_side_effect=ValueError('ledger write refused'))
        self.assertEqual(str(result), 'ledger write refused')
        self.assertEqual(state['questions']['qid']['status'], 'sent')
        self.assertEqual(files, {})

    def test_worker_recording_retry_persists_digest_and_accepts_same_digest(self):
        message = 'process stopped during append'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = owner_fixture.write(root)
            state, _ = self.pending_state(root)
            paths = (state, Path(files['LEDGER']), Path(files['OWNER_CHAIN']),
                     Path(files['OWNER_CHAIN_PLAN']))
            observed = []

            def fail_once(*_args, **_kwargs):
                question = json.loads(state.read_text())['questions']['qid']
                observed.append(dict(question))
                if len(observed) == 1:
                    raise OSError(message)
                return _append_mock_worker_record(
                    *_args[:6], _kwargs['marker'], _kwargs['origin'])

            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(owner_record, 'record', side_effect=fail_once) as record:
                with self.assertRaisesRegex(OSError, f'^{message}$'):
                    ingress.submit(json.dumps(self.payload()).encode())
                retry = json.loads(state.read_text())['questions']['qid']
                self.assertEqual(observed[0]['status'], 'worker-recording')
                self.assertEqual(observed[0]['worker_answer_sha256'],
                                 hashlib.sha256(b'yes').hexdigest())
                self.assertEqual(retry['status'], 'worker-recording')
                self.assertEqual(retry['worker_answer_sha256'],
                                 hashlib.sha256(b'yes').hexdigest())
                result = ingress.submit(json.dumps(self.payload()).encode())
                self.assertEqual(set(result), {
                    'line', 'timestamp', 'reference', 'block', 'storage_key', 'question_id',
                    'envelope_sha256', 'answer_sha256', 'block_sha256', 'chain_sha256'})
                after = json.loads(state.read_text())['questions']['qid']
                self.assertEqual(after['status'], 'answered')
                self.assertEqual(set(after['receipt']), {'line', 'timestamp', 'reference', 'block'})
                self.assertEqual(record.call_count, 2)
                self.assertEqual(record.call_args.kwargs['origin'], 'worker')
                self.assertEqual(record.call_args.kwargs['marker'], 'WORKER question_id=qid storage_key=qid')
                self.assertEqual(observed[1]['status'], 'worker-recording')

    def test_worker_evidence_runs_real_inventory_and_owner_require(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / 'state'
            tasks = root / 'tasks'
            fixture = prepare_owner_evidence(tasks, state)
            (state / 'fix-round-limit').write_bytes(
                b'8\n' + b' ' * (decision_inventory.DECISION_BYTES - 2))
            ledger = fixture['ledger']
            chain = fixture['chain']
            old = ledger.read_text()
            old_rows = CHAIN.decode(chain.read_text())
            from owner_channel import MARKER
            receipt_row = next(row for row in old_rows if MARKER.search(row[4]))
            key = 'K WORKER question_id=qid storage_key=qid'
            answer_block = (f'- 2026-11-27T00:00:00Z OWNER chat {key} '
                            'Question: «Approve?» Answer verbatim: «yes»')
            ledger.write_text(old + answer_block + '\n')
            plan = CHAIN.seed_plan(chain.read_text())
            expected = CHAIN.inventory(ledger.read_text(), plan)
            blocks = []
            for row in expected:
                value = json.loads(row[4])
                origin = 'worker' if row[1] in (receipt_row[1], expected[-1][1]) else None
                blocks.append((row[1], value, origin))
            rows = CHAIN.chain_rows(blocks)
            chain.write_text(CHAIN.encode(rows))
            checkpoint = fixture['checkpoint']
            checkpoint_value = json.loads(checkpoint.read_text())
            checkpoint_value['head'] = rows[-1][3]
            checkpoint.write_text(json.dumps(checkpoint_value))
            files = decision_inventory.snapshot(state)['files']
            inventory = {'version': 1, 'generation': decision_inventory.snapshot_digest(files),
                         'files': files}
            owner_evidence = {
                'ledger_b64': base64.b64encode(ledger.read_bytes()).decode(),
                'chain_b64': base64.b64encode(chain.read_bytes()).decode(),
                'checkpoint_b64': base64.b64encode(checkpoint.read_bytes()).decode(),
                'telegram_receipts': {
                    uid: base64.b64encode(path.read_bytes()).decode()
                    for uid, path in fixture['receipts'].items()},
            }
            owner_evidence['generation'] = hashlib.sha256(json.dumps(
                owner_evidence, sort_keys=True, separators=(',', ':'),
                ensure_ascii=False).encode()).hexdigest()
            inventory_raw = json.dumps(inventory, sort_keys=True, separators=(',', ':')).encode()
            evidence_raw = json.dumps(owner_evidence, sort_keys=True,
                                      separators=(',', ':')).encode()
            binding_raw = json.dumps({
                'inventory_sha256': hashlib.sha256(inventory_raw).hexdigest(),
                'evidence_sha256': hashlib.sha256(evidence_raw).hexdigest(),
            }, sort_keys=True, separators=(',', ':')).encode()
            (state / 'decision-inventory.json').write_bytes(inventory_raw)
            (state / 'decision-owner-evidence.json').write_bytes(evidence_raw)
            (state / 'decision-owner-evidence.binding.json').write_bytes(binding_raw)
            from plan_owner import PAIR
            pair = PAIR.fullmatch(answer_block)
            checked = []

            def real_require(block_value, selected_rows, **kwargs):
                checked.append((kwargs.get('state'), kwargs.get('selected_span')))
                pair_value = PAIR.fullmatch(block_value)
                if pair_value and ' WORKER question_id=qid' in pair_value[1]:
                    return
                return require_owner(block_value, selected_rows, **kwargs)

            envelope = {
                'version': 1, 'storage_key': 'qid', 'question_id': 'qid', 'key': 'K',
                'question': 'Approve?',
                'answer': pair[3], 'origin': 'worker', 'source_head': rows[-1][3],
                'evidence': {
                    'inventory_b64': base64.b64encode(inventory_raw).decode(),
                    'sidecar_b64': base64.b64encode(evidence_raw).decode(),
                    'binding_b64': base64.b64encode(binding_raw).decode(),
                },
            }
            decoded = ingress.decode(json.dumps(envelope).encode())
            with patch.object(ingress, 'require_owner', side_effect=real_require):
                self.assertEqual(ingress._evidence(decoded, state),
                                 ('K', 'Approve?', 'yes'))
            self.assertIn((state, receipt_row[1]), checked)
            self.assertIn((state, expected[-1][1]), checked)

            record = {'version': inventory['version'],
                      'generation': inventory['generation'],
                      'files': inventory['files'], 'owner_evidence': owner_evidence}

            def wrong_provider(path, missing=None):
                if path.name == 'decision-inventory.json':
                    return inventory_raw
                if path.name == 'decision-owner-evidence.json':
                    return evidence_raw
                if path.name == 'fix-round-limit':
                    return b'wrong bytes'
                return missing

            with self.assertRaisesRegex(ValueError, '^worker decision file differs$'):
                decision_inventory.read_worker_evidence(
                    state, record, read_file=wrong_provider)
            bad = dict(decoded, evidence=dict(decoded['evidence'], inventory_b64=
                                              base64.b64encode(b'{}').decode()))
            with self.assertRaisesRegex(ValueError, '^worker evidence schema invalid$'):
                ingress._evidence(bad, state)

            oversized_files = dict(inventory['files'])
            oversized_files['fix-round-limit'] = base64.b64encode(
                b'x' * (decision_inventory.DECISION_BYTES + 1)).decode()
            oversized_inventory = {
                'version': 1,
                'generation': decision_inventory.snapshot_digest(oversized_files),
                'files': oversized_files,
            }
            oversized_raw = json.dumps(
                oversized_inventory, sort_keys=True, separators=(',', ':')).encode()
            too_large = dict(decoded, evidence=dict(decoded['evidence'], inventory_b64=
                                                    base64.b64encode(oversized_raw).decode()))
            with self.assertRaisesRegex(ValueError, '^worker evidence base64 invalid$'):
                ingress._evidence(too_large, state)

    def test_evidence_boundaries_keep_exact_limits_and_refuse_one_over(self):
        limits = [('inventory_b64', 1024 * 1024),
                  ('sidecar_b64', 18 * 1024 * 1024), ('binding_b64', 4096)]
        for field, limit in limits:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                inventory = b'{"version":1,"generation":"' + b'b' * 64 + b'","files":{}}'
                sidecar = b'{}'
                binding = b'{}'
                raw_values = {'inventory_b64': inventory, 'sidecar_b64': sidecar,
                              'binding_b64': binding}
                raw_values[field] += b' ' * (limit - len(raw_values[field]))
                def candidate(values):
                    encoded = {name: base64.b64encode(data).decode()
                               for name, data in values.items()}
                    value = self.payload(evidence=encoded, source_head='c' * 64)
                    rows = {'chain_rows': self.evidence_row(), 'receipts': {}}
                    with patch.object(ingress.decision_inventory,
                                      'read_worker_evidence', return_value=rows), \
                            patch.object(ingress, 'require_owner'):
                        return ingress._evidence(value, root)

                self.assertEqual(candidate(raw_values), ('K', 'Approve?', 'yes'))
                too_large = dict(raw_values)
                too_large[field] += b'x'
                with self.assertRaisesRegex(
                        ValueError, '^worker evidence base64 invalid$'):
                    candidate(too_large)

        for size in (decision_inventory.DECISION_BYTES,
                     decision_inventory.DECISION_BYTES + 1):
            with self.subTest(kind='decision file', size=size):
                encoded = base64.b64encode(b'x' * size).decode()
                inventory = {'version': 1, 'generation': 'b' * 64,
                             'files': {'fix-round-limit': encoded}}
                payload = self.payload(
                    source_head='c' * 64,
                    evidence={
                        'inventory_b64': base64.b64encode(
                            json.dumps(inventory).encode()).decode(),
                        'sidecar_b64': base64.b64encode(b'{}').decode(),
                        'binding_b64': base64.b64encode(b'{}').decode(),
                    })

                def read_evidence(state, _record, read_file):
                    read_file(state / 'fix-round-limit')
                    return {'chain_rows': self.evidence_row(), 'receipts': {}}

                with patch.object(ingress.decision_inventory, 'read_worker_evidence',
                                  side_effect=read_evidence), \
                        patch.object(ingress, 'require_owner'):
                    if size == decision_inventory.DECISION_BYTES:
                        self.assertEqual(ingress._evidence(payload, Path('/tmp')),
                                         ('K', 'Approve?', 'yes'))
                    else:
                        with self.assertRaisesRegex(
                                ValueError, '^worker evidence base64 invalid$'):
                            ingress._evidence(payload, Path('/tmp'))

    def evidence_row(self):
        return [['1', '1-1', 'a' * 64, 'c' * 64,
                 json.dumps('- 2026-11-27T00:00:00Z OWNER chat K WORKER question_id=qid storage_key=qid '
                            'Question: «Approve?» Answer verbatim: «yes»'), 'worker']]

    def test_owner_receipt_provider_preserves_fallback_and_inventory_version(self):
        inventory = b'{"version":2,"generation":"' + b'b' * 64 + b'","files":{}}'
        payload = self.payload(
            source_head='c' * 64,
            evidence={'inventory_b64': base64.b64encode(inventory).decode(),
                      'sidecar_b64': base64.b64encode(b'{}').decode(),
                      'binding_b64': base64.b64encode(b'{}').decode()})
        sentinel = object()
        captured = []

        def read_evidence(_state, record, read_file):
            captured.append(record)
            return {'chain_rows': self.evidence_row(), 'receipts': {}}

        def inspect_reader(_block, _rows, *, state, read_file, selected_span):
            self.assertEqual(selected_span, '1-1')
            self.assertIs(read_file(Path('/tmp/owner-telegram/missing.json'),
                                    missing=sentinel), sentinel)

        with patch.object(ingress.decision_inventory, 'read_worker_evidence',
                          side_effect=read_evidence), \
                patch.object(ingress, 'require_owner', side_effect=inspect_reader):
            self.assertEqual(ingress._evidence(payload, Path('/tmp')),
                             ('K', 'Approve?', 'yes'))
        self.assertEqual(captured[0]['version'], 2)

    def test_owner_state_limits_quarantine_and_private_pending_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'state.json'
            path.write_bytes(b'{}' + b' ' * (ingress.MAX_OWNER_STATE_BYTES - 2))
            self.assertEqual(ingress._read_state(path), {})
            path.write_bytes(b'{}' + b' ' * (ingress.MAX_OWNER_STATE_BYTES - 1))
            with self.assertRaisesRegex(
                    ValueError, '^regular bounded repair record required: state.json$'):
                ingress._read_state(path)
        class NoRead:
            def read(self, *_args):
                raise AssertionError('pending fetch read stdin')
        command = ('python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py '
                   'owner-pending-fetch')
        result = SimpleNamespace(returncode=0, stdout=b'[]', stderr=b'')
        with patch.object(ingress, 'pending', return_value=[]), \
                patch.object(ingress.sys, 'stdin', type('Input', (), {'buffer': NoRead()})()):
            self.assertEqual(ingress.main(['owner-pending-fetch']), 0)
        with patch.object(sync_dispatch.sys, 'stdin', type('Input', (), {'buffer': NoRead()})()), \
                patch.object(sync_dispatch.sys, 'stdout') as output, \
                patch.object(sync_dispatch.subprocess, 'run', return_value=result):
            self.assertEqual(sync_dispatch.dispatch(command), 0)
        output.buffer.write.assert_called_once_with(b'[]')

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ingress._quarantine(root, b'payload')
            mode = (root / 'owner-worker-quarantine').stat().st_mode & 0o777
            state = root / 'owner-telegram-state.json'
            state.write_text('{"questions":{}}')
            with patch.object(ingress, '_paths', return_value=(state, None, None, None)):
                self.assertEqual(ingress.pending(), [])
            self.assertTrue((root / '.owner-telegram.lock').exists())
            self.assertFalse((root / '.other.lock').exists())
        self.assertEqual(mode, 0o700)

    def test_bridge_stores_constructor_origin(self):
        from sup.tests import test_owner_telegram as telegram_fixture
        test_case = telegram_fixture.Telegram()
        test_case.setUp()
        try:
            bridge = telegram.Bridge(
                test_case.state, test_case.root / 'ledger', test_case.root / 'chain.tsv',
                test_case.root / 'plan.json', test_case.config,
                transport=test_case.transport, sleep=lambda _delay: None, origin='worker')
            self.assertEqual(bridge.origin, 'worker')
        finally:
            test_case.doCleanups()


class OwnerRecordOriginRecoveryTests(unittest.TestCase):
    def test_worker_origin_append_exact_chain_cap_accounts_for_origin_column(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ledger, chain, plan_path, old, chain_text, plan = _owner_files(root)
            stamp = '2026-11-27T00:00:00Z'
            block = f'- {stamp} OWNER chat NEXT Question: «Q?» Answer verbatim: «A»'
            addition = block + '\n'
            line = old.count('\n') + 1
            head = CHAIN.verify(chain_text, CHAIN.inventory(old, plan))
            ledger.write_text(old + addition)
            expected = CHAIN.inventory(old + addition, plan)
            rows = CHAIN.append_one(chain_text, expected, line, stamp,
                                    expected_head=head, origin='worker')
            legacy_rows = CHAIN.append_one(
                chain.read_text(), expected, line, stamp, expected_head=head)
            legacy_size = len(CHAIN.encode(legacy_rows).encode())
            pending = dict(before_length=len(old), before_sha256=CHAIN.digest(old),
                           after_sha256=CHAIN.digest(old + addition), addition=addition,
                           line=line, stamp=stamp, head=head, block=block, origin='worker')
            with patch.object(owner_record, 'MAX_CHAIN_BYTES', legacy_size):
                with self.assertRaisesRegex(
                        ValueError, '^owner chain would exceed byte limit$'):
                    owner_record._check_proposed(old, chain.read_text(), plan, pending,
                                                 addition=addition)

    def test_recovery_validates_matching_chain_row_one(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ledger, chain, plan, old, chain_text, plan_value = _owner_files(root)
            prior_rows = CHAIN.decode(chain_text)
            first_line, last_line = (int(part) for part in prior_rows[0][1].split('-'))
            lines = old.splitlines(keepends=True)
            prefix = ''.join(lines[:first_line - 1])
            addition = ''.join(lines[first_line - 1:last_line])
            first_block = json.loads(prior_rows[0][4])
            matching_block = next(row for row in CHAIN.inventory(
                old, plan_value) if row[1] == prior_rows[0][1])
            pending = dict(before_length=len(prefix), before_sha256=CHAIN.digest(prefix),
                           after_sha256=CHAIN.digest(prefix + addition), addition=addition,
                           line=first_line, stamp=CHAIN.OWNER.match(first_block)[1],
                           head=CHAIN.SEED_HEAD, block=json.loads(matching_block[4]))
            self.assertEqual(prior_rows[0][0], '1')
            owner_record._finish(ledger, chain, plan, pending)


if __name__ == '__main__':
    unittest.main()
