"""Selected-state rollout receipt checks for owner record and Telegram finish."""
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests import owner_fixture
import owner_record
import owner_telegram as telegram
from owner_worker import rollout
from plan_owner import CHAIN


class StateBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = owner_fixture.write(self.root)
        self.valid_state = self.root / 'valid-state'
        self.valid_state.mkdir()
        self.empty_state = self.root / 'empty-state'
        self.empty_state.mkdir()
        self.issue_receipt(self.valid_state)
        require = patch.object(rollout.owner_channel, 'require')
        require.start()
        self.addCleanup(require.stop)

    def issue_receipt(self, state):
        first = 'a' * 64
        second = 'b' * 64
        readers = rollout.reader_set(SUP.parent)
        reader_bytes = json.dumps(readers, sort_keys=True, separators=(',', ':')).encode()
        reader_digest = hashlib.sha256(reader_bytes).hexdigest()
        question = rollout.QUESTION.format(first=first, second=second, digest=reader_digest)
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        paths = owner_fixture.write(self.root, extra=block)
        with patch.object(rollout.owner_channel, 'require'):
            rollout.issue(
                first, second, 'ledger:2026-11-30T00:00:00Z#L2312',
                paths['LEDGER'], paths['OWNER_CHAIN'], paths['OWNER_CHAIN_PLAN'],
                state, root=SUP.parent)

    def record(self, origin, state):
        return owner_record.record(
            self.paths['LEDGER'], self.paths['OWNER_CHAIN'], self.paths['OWNER_CHAIN_PLAN'],
            'NEXT', 'Authorize next?', 'yes', timestamp='2026-11-30T00:00:00Z',
            origin=origin, state=state)

    def pending_journal(self, origin, receipt_required=False):
        ledger = Path(self.paths['LEDGER'])
        chain = Path(self.paths['OWNER_CHAIN'])
        old = ledger.read_text()
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        head = CHAIN.verify(chain.read_text(), CHAIN.inventory(old, plan))
        stamp = '2026-11-30T00:00:00Z'
        block = f'- {stamp} OWNER chat NEXT Question: «Authorize next?» Answer verbatim: «yes»'
        addition = block + '\n'
        pending = {
            'before_length': len(old),
            'before_sha256': CHAIN.digest(old),
            'after_sha256': CHAIN.digest(old + addition),
            'addition': addition,
            'line': old.count('\n') + 1,
            'stamp': stamp,
            'head': head,
            'block': block,
            'origin': origin,
        }
        if receipt_required:
            pending['receipt_required'] = True
        journal = ledger.with_name(ledger.name + '.owner-record.pending.json')
        owner_record.atomic(journal, json.dumps(pending).encode())
        return journal, chain

    def test_record_state_parameter_defaults_to_none(self):
        self.assertIsNone(inspect.signature(owner_record.record).parameters['state'].default)

    def test_origin_allowed_state_parameter_defaults_to_none(self):
        self.assertIsNone(inspect.signature(owner_record._origin_allowed).parameters['state'].default)

    def test_explicit_state_with_valid_receipt_records_central_beside_an_empty_environment(self):
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.empty_state)}):
            self.record('central', self.valid_state)
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'central')

    def test_explicit_malformed_receipt_refuses_beside_a_valid_environment(self):
        (self.empty_state / 'owner-rollout-receipt.json').write_bytes(b'{')
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.valid_state)}):
            with self.assertRaises(ValueError) as raised:
                self.record('central', self.empty_state)
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')

    def test_environment_is_used_when_no_state_is_given(self):
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.valid_state)}):
            self.record('central', None)
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'central')
        other_root = self.root / 'without-receipt'
        other_root.mkdir()
        paths = owner_fixture.write(other_root)
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.empty_state)}):
            owner_record.record(
                paths['LEDGER'], paths['OWNER_CHAIN'], paths['OWNER_CHAIN_PLAN'],
                'NEXT', 'Authorize next?', 'yes', origin='central', state=None)
        rows = CHAIN.decode(Path(paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'legacy')

    def test_worker_origin_follows_the_explicit_state(self):
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.empty_state)}):
            self.record('worker', self.valid_state)
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'worker')

    def test_required_journal_recovery_reads_the_explicit_state(self):
        journal, chain = self.pending_journal('central', receipt_required=True)
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.empty_state)}):
            self.record(None, self.valid_state)
        rows = CHAIN.decode(chain.read_text())
        self.assertEqual(CHAIN.row_origin(rows[-2]), 'central')
        self.assertFalse(journal.exists())

    def test_required_journal_recovery_refuses_when_the_explicit_state_has_no_receipt(self):
        journal, _ = self.pending_journal('central', receipt_required=True)
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.valid_state)}):
            with self.assertRaises(ValueError) as raised:
                self.record(None, self.empty_state)
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')
        self.assertTrue(journal.exists())

    def test_worker_journal_without_marker_recovery_reads_the_explicit_state(self):
        journal, chain = self.pending_journal('worker')
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.empty_state)}):
            self.record(None, self.valid_state)
        rows = CHAIN.decode(chain.read_text())
        self.assertEqual(CHAIN.row_origin(rows[-2]), 'worker')
        self.assertFalse(journal.exists())

    def test_worker_journal_without_marker_refuses_when_the_explicit_state_has_no_receipt(self):
        journal, _ = self.pending_journal('worker')
        with patch.dict(os.environ, {'OWNER_APPROVAL_STATE': str(self.valid_state)}):
            with self.assertRaises(ValueError) as raised:
                self.record(None, self.empty_state)
        self.assertEqual(str(raised.exception),
                         'worker origin requires a validated rollout receipt')
        self.assertTrue(journal.exists())

    def test_finish_passes_origin_and_the_bridge_state_to_record(self):
        for origin in (None, 'central'):
            with self.subTest(origin=origin):
                bridge = telegram.Bridge(
                    self.root / ('bridge-' + str(origin)), self.paths['LEDGER'],
                    self.paths['OWNER_CHAIN'], self.paths['OWNER_CHAIN_PLAN'], origin=origin)
                q = {
                    'key': 'NEXT',
                    'question': 'Authorize next?',
                    'pending': {'raw': '{}', 'update_id': 1, 'callback_id': 'cb', 'answer': 'yes'},
                    'message_id': 2,
                    'chat_id': 3,
                    'question_sha256': 'a' * 64,
                }
                data = {'questions': {'q': q}}
                with patch.object(bridge, 'load', return_value={}), \
                        patch.object(bridge, 'acknowledge'), \
                        patch.object(bridge, 'archive'), \
                        patch.object(bridge, 'save'), \
                        patch.object(bridge, 'audit'), \
                        patch.object(bridge, 'complete'), \
                        patch.object(bridge, 'notify'), \
                        patch.object(telegram, 'record', return_value={'line': 1}) as record:
                    bridge.finish(data, q)
                self.assertEqual(record.call_args.kwargs['origin'], origin)
                self.assertEqual(record.call_args.kwargs['state'], bridge.state)


if __name__ == '__main__':
    unittest.main()
