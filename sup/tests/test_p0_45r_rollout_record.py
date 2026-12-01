"""Receipt-aware central and worker origin append regressions."""
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import owner_fixture
import owner_record
from owner_worker import rollout
from plan_owner import CHAIN


class RolloutRecord(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = owner_fixture.write(self.root)
        self.state = self.root / 'state'
        self.state.mkdir()

    def record(self, origin):
        return owner_record.record(self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                                   self.paths['OWNER_CHAIN_PLAN'], 'NEXT', 'Authorize next?',
                                   'yes', timestamp='2026-11-30T00:00:00Z', origin=origin)

    def pending_journal(self, origin):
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
            'receipt_required': True,
        }
        journal = ledger.with_name(ledger.name + '.owner-record.pending.json')
        owner_record.atomic(journal, json.dumps(pending).encode())
        return journal, chain

    def test_no_receipt_worker_refusal_is_unchanged(self):
        with self.assertRaises(ValueError) as raised:
            self.record('worker')
        self.assertEqual(str(raised.exception),
                         'worker origin requires a validated rollout receipt')

    def test_malformed_receipt_fails_closed(self):
        (self.state / 'owner-rollout-receipt.json').write_bytes(b'{')
        with patch.dict('os.environ', {'OWNER_APPROVAL_STATE': str(self.state)}):
            with self.assertRaises(ValueError) as raised:
                self.record('worker')
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')

    def test_origin_journal_recovery_preserves_origin(self):
        journal, chain = self.pending_journal('worker')
        with patch.object(owner_record, '_origin_allowed', return_value=True):
            with patch.object(rollout, 'read_receipt', return_value=b'{}'):
                self.record(None)
        rows = CHAIN.decode(chain.read_text())
        self.assertEqual(CHAIN.row_origin(rows[-2]), 'worker')
        self.assertFalse(journal.exists())

    def test_origin_journal_revalidates_required_receipt(self):
        journal, _ = self.pending_journal('worker')
        with patch.object(owner_record, '_origin_allowed', return_value=False):
            with self.assertRaises(ValueError) as raised:
                self.record(None)
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')
        self.assertTrue(journal.exists())

    def test_central_recovery_refuses_removed_required_receipt(self):
        journal, _ = self.pending_journal('central')
        with patch.dict('os.environ', {'OWNER_APPROVAL_STATE': str(self.state)}):
            with patch.object(rollout, 'read_receipt', return_value=None):
                with self.assertRaises(ValueError) as raised:
                    self.record(None)
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')
        self.assertTrue(journal.exists())

    def test_central_recovery_refuses_changed_required_receipt(self):
        journal, _ = self.pending_journal('central')
        with patch.dict('os.environ', {'OWNER_APPROVAL_STATE': str(self.state)}):
            with patch.object(rollout, 'read_receipt', return_value=b'changed'):
                with patch.object(rollout, 'validate_receipt',
                                  side_effect=ValueError('owner rollout receipt invalid')):
                    with self.assertRaises(ValueError) as raised:
                        self.record(None)
        self.assertEqual(str(raised.exception), 'owner rollout receipt invalid')
        self.assertTrue(journal.exists())

    def test_central_recovery_completes_with_valid_required_receipt(self):
        journal, chain = self.pending_journal('central')
        with patch.dict('os.environ', {'OWNER_APPROVAL_STATE': str(self.state)}):
            with patch.object(rollout, 'read_receipt', return_value=b'valid'):
                with patch.object(rollout, 'validate_receipt', return_value={}):
                    self.record(None)
        rows = CHAIN.decode(chain.read_text())
        self.assertEqual(CHAIN.row_origin(rows[-2]), 'central')
        self.assertFalse(journal.exists())

    def test_central_without_receipt_stays_legacy(self):
        self.record('central')
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'legacy')

    def test_central_after_receipt_records_central(self):
        with patch('owner_worker.rollout.validate_receipt', return_value=True):
            with patch('owner_worker.rollout.read_receipt', return_value=b'{}'):
                self.record('central')
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'central')

    def test_worker_after_receipt_records_worker(self):
        with patch('owner_worker.rollout.validate_receipt', return_value=True):
            with patch('owner_worker.rollout.read_receipt', return_value=b'{}'):
                self.record('worker')
        rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.assertEqual(CHAIN.row_origin(rows[-1]), 'worker')

    def test_real_issued_receipt_allows_central_and_worker_records(self):
        first = 'a' * 64
        second = 'b' * 64
        readers = rollout.reader_set(SUP.parent)
        reader_bytes = json.dumps(readers, sort_keys=True, separators=(',', ':')).encode()
        reader_digest = hashlib.sha256(reader_bytes).hexdigest()
        question = rollout.QUESTION.format(first=first, second=second,
                                           digest=reader_digest)
        marker = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                  ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest())
        block = ('- 2026-11-30T00:00:00Z OWNER chat R' + marker +
                 ' Question: «' + question + '» Answer verbatim: «اعتمد»')
        paths = owner_fixture.write(self.root, extra=block)
        with patch.object(rollout.owner_channel, 'require'):
            destination, digest = rollout.issue(
                first, second, 'ledger:2026-11-30T00:00:00Z#L2312',
                paths['LEDGER'], paths['OWNER_CHAIN'], paths['OWNER_CHAIN_PLAN'],
                self.state, root=SUP.parent)
        raw = destination.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
        self.assertEqual(rollout.read_receipt(self.state), raw)
        with patch.dict('os.environ', {'OWNER_APPROVAL_STATE': str(self.state)}):
            with patch.object(rollout.owner_channel, 'require'):
                for origin in ('central', 'worker'):
                    owner_record.record(
                        paths['LEDGER'], paths['OWNER_CHAIN'], paths['OWNER_CHAIN_PLAN'],
                        'NEXT-' + origin, 'Authorize ' + origin + '?', 'yes',
                        timestamp='2026-11-30T00:00:01Z', origin=origin)
        rows = CHAIN.decode(Path(paths['OWNER_CHAIN']).read_text())
        self.assertEqual([CHAIN.row_origin(row) for row in rows[-2:]], ['central', 'worker'])

    def test_receipt_mode_and_atomic_write(self):
        raw = b'{}\n'
        with patch.object(rollout, 'validate_receipt', return_value={}):
            with patch.object(owner_record, 'atomic', wraps=owner_record.atomic) as writer:
                target = rollout.install(raw, 'b' * 64, self.paths['LEDGER'],
                                         self.paths['OWNER_CHAIN'],
                                         self.paths['OWNER_CHAIN_PLAN'], self.state)
        writer.assert_called_once_with(target, raw)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_receipt_file_mode_is_private(self):
        with patch.object(rollout, 'validate_receipt', return_value={}):
            target = rollout.install(b'{}\n', 'b' * 64, self.paths['LEDGER'],
                                     self.paths['OWNER_CHAIN'],
                                     self.paths['OWNER_CHAIN_PLAN'], self.state)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)


if __name__ == '__main__':
    unittest.main()
