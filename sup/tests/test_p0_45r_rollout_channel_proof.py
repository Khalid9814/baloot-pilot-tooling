"""Independent regression cases for rollout approval proof and CLI seams."""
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

from owner_worker import rollout
from plan_owner import CHAIN
from sup.tests import owner_fixture


INVALID = 'owner rollout receipt invalid'


class RolloutChannelProof(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.first = 'a' * 64
        self.second = 'b' * 64
        self.readers = rollout.reader_set(SUP.parent)
        self.reader_digest = hashlib.sha256(rollout.canonical(self.readers)).hexdigest()
        self.question = rollout.QUESTION.format(first=self.first, second=self.second,
                                                digest=self.reader_digest)
        self.block = self.make_block(self.question)
        extra = self.block + '\n' + (
            '- 2026-11-30T00:01:00Z OWNER chat NEXT Question: «More?» Answer verbatim: «yes»')
        self.paths = owner_fixture.write(self.root, extra=extra)
        self.rows = CHAIN.decode(Path(self.paths['OWNER_CHAIN']).read_text())
        self.row = next(row for row in self.rows if json.loads(row[4]) == self.block)
        self.value = self.payload()

    def make_block(self, question, answer='اعتمد', stamp='2026-11-30T00:00:00Z', marker=True):
        telegram = ''
        if marker:
            qhash = hashlib.sha256(question.encode()).hexdigest()
            telegram = (' TELEGRAM update_id=1 message_id=1 from=1 raw_sha256=' + 'a' * 64 +
                        ' question_sha256=' + qhash)
        return (f'- {stamp} OWNER chat R{telegram} Question: «{question}» '
                f'Answer verbatim: «{answer}»')

    def payload(self):
        block = json.loads(self.row[4])
        stamp = CHAIN.OWNER.match(block)[1]
        line = self.row[1].split('-')[0]
        return {
            'schema': 1,
            'generations': {'khalidWorks': self.first, 'sknana': self.second},
            'chain_head': self.row[3],
            'row_count': int(self.row[0]),
            'readers': self.readers,
            'readers_sha256': self.reader_digest,
            'owner_approval': {
                'reference': f'ledger:{stamp}#L{line}',
                'block_sha256': hashlib.sha256(block.encode()).hexdigest(),
                'question_sha256': hashlib.sha256(self.question.encode()).hexdigest(),
            },
        }

    def test_approval_proof_receives_the_selected_span(self):
        rows = self.rows[:self.rows.index(self.row) + 1]
        with patch.object(rollout, '_inputs', return_value=('', '', rows, {})):
            with patch.object(rollout.owner_channel, 'require') as require:
                rollout._approval(self.value, 'ledger', 'chain', 'plan', self.state)
        require.assert_called_once_with(json.loads(self.row[4]), rows, self.state,
                                        read_file=None, selected_span=self.row[1])

    def test_approval_proof_receives_the_decoded_selected_block(self):
        selected = json.loads(self.row[4])
        rows = self.rows[:self.rows.index(self.row) + 1]
        with patch.object(rollout, '_inputs', return_value=('', '', rows, {})):
            with patch.object(rollout.owner_channel, 'require') as require:
                rollout._approval(self.value, 'ledger', 'chain', 'plan', self.state)
        self.assertEqual(require.call_args.args[0], selected)

    def test_prefix_verification_rejects_unselected_ledger_block_change(self):
        ledger = Path(self.paths['LEDGER'])
        before = ledger.read_text()
        unselected = json.loads(self.rows[-1][4])
        changed = before.replace(unselected, unselected + ' altered', 1)
        self.assertNotEqual(changed, before)
        ledger.write_text(changed)
        chain_text = Path(self.paths['OWNER_CHAIN']).read_text()
        self.assertEqual(CHAIN.decode(chain_text), self.rows)
        policy = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        expected = CHAIN.inventory(changed, policy)
        with self.assertRaises(ValueError):
            CHAIN.verify(chain_text, expected, allow_prefix=True)
        raw = rollout.canonical(self.value) + b'\n'
        with patch.object(rollout, 'reader_set', return_value=self.readers):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(raw, self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                                             self.paths['OWNER_CHAIN_PLAN'], self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_row_count_mismatch_is_independent_of_chain_head(self):
        value = dict(self.value, row_count=int(self.value['row_count']) - 1)
        rows = [list(row) for row in self.rows]
        rows[-2][3] = value['chain_head']
        with patch.object(rollout, 'reader_set', return_value=self.readers):
            with patch.object(rollout, '_approval', return_value=(rows, self.row)):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(rollout.canonical(value) + b'\n',
                                             self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                                             self.paths['OWNER_CHAIN_PLAN'], self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_readers_digest_mismatch_with_bound_approval_refuses(self):
        wrong_digest = 'f' * 64
        question = rollout.QUESTION.format(first=self.first, second=self.second,
                                           digest=wrong_digest)
        block = self.make_block(question)
        extra = block + '\n' + (
            '- 2026-11-30T00:01:00Z OWNER chat NEXT Question: «More?» Answer verbatim: «yes»')
        fixture = self.root / 'wrong-digest'
        fixture.mkdir()
        paths = owner_fixture.write(fixture, extra=extra)
        rows = CHAIN.decode(Path(paths['OWNER_CHAIN']).read_text())
        row = next(item for item in rows if json.loads(item[4]) == block)
        stamp = CHAIN.OWNER.match(block)[1]
        line = row[1].split('-')[0]
        value = {
            'schema': 1,
            'generations': {'khalidWorks': self.first, 'sknana': self.second},
            'chain_head': row[3],
            'row_count': int(row[0]),
            'readers': self.readers,
            'readers_sha256': wrong_digest,
            'owner_approval': {
                'reference': f'ledger:{stamp}#L{line}',
                'block_sha256': hashlib.sha256(block.encode()).hexdigest(),
                'question_sha256': hashlib.sha256(question.encode()).hexdigest(),
            },
        }
        with patch.object(rollout, 'reader_set', return_value=self.readers):
            with patch.object(rollout.owner_channel, 'require'):
                with self.assertRaises(ValueError) as raised:
                    rollout.validate_receipt(rollout.canonical(value) + b'\n',
                                             paths['LEDGER'], paths['OWNER_CHAIN'],
                                             paths['OWNER_CHAIN_PLAN'], self.state)
        self.assertEqual(str(raised.exception), INVALID)

    def test_issue_keeps_proof_write_readback_proof_order(self):
        events = []
        atomic = rollout.owner_record.atomic
        read = rollout.records.read

        def record_proof(*args, **kwargs):
            events.append('proof')

        def record_write(*args, **kwargs):
            events.append('write')
            return atomic(*args, **kwargs)

        def record_read(*args, **kwargs):
            if Path(args[0]).name == 'owner-rollout-receipt.json':
                events.append('read')
            return read(*args, **kwargs)

        with patch.object(rollout.owner_channel, 'require', side_effect=record_proof):
            with patch.object(rollout.owner_record, 'atomic', side_effect=record_write):
                with patch.object(rollout.records, 'read', side_effect=record_read):
                    rollout.issue(self.first, self.second,
                                  self.value['owner_approval']['reference'],
                                  self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                                  self.paths['OWNER_CHAIN_PLAN'], self.state, root=SUP.parent)
        self.assertEqual(events, ['proof', 'write', 'read', 'proof'])

    def test_second_issue_proof_refusal_keeps_written_receipt_and_exact_error(self):
        calls = 0

        def refuse_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError('telegram proof refused')

        with patch.object(rollout.owner_channel, 'require', side_effect=refuse_second):
            with self.assertRaises(ValueError) as raised:
                rollout.issue(self.first, self.second,
                              self.value['owner_approval']['reference'],
                              self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                              self.paths['OWNER_CHAIN_PLAN'], self.state, root=SUP.parent)
        self.assertEqual(str(raised.exception), INVALID)
        self.assertTrue((self.state / 'owner-rollout-receipt.json').is_file())

    def test_first_issue_proof_refusal_keeps_exact_error_and_no_destination(self):
        with patch.object(rollout.owner_channel, 'require',
                          side_effect=ValueError('telegram proof refused')):
            with self.assertRaises(ValueError) as raised:
                rollout.issue(self.first, self.second,
                              self.value['owner_approval']['reference'],
                              self.paths['LEDGER'], self.paths['OWNER_CHAIN'],
                              self.paths['OWNER_CHAIN_PLAN'], self.state, root=SUP.parent)
        self.assertEqual(str(raised.exception), 'telegram proof refused')
        self.assertFalse((self.state / 'owner-rollout-receipt.json').exists())

    def test_cli_issue_and_install_use_absolute_fixture_paths(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        state = self.root / 'cli-state'
        bad_receipt = self.root / 'bad-receipt.json'
        bad_receipt.write_bytes(b'{}\n')
        common = ['--ledger', self.paths['LEDGER'], '--chain', self.paths['OWNER_CHAIN'],
                  '--plan', self.paths['OWNER_CHAIN_PLAN'], '--state', str(state)]
        issue = subprocess.run(
            [sys.executable, '-B', '-m', 'owner_worker.rollout', *common, 'issue',
             '--khalidworks-generation', self.first, '--sknana-generation', self.second,
             '--approval-reference', 'not-a-ledger-reference'],
            cwd=SUP, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(issue.returncode, 1)
        self.assertEqual(issue.stderr.strip(), INVALID)
        self.assertFalse((state / 'owner-rollout-receipt.json').exists())
        install = subprocess.run(
            [sys.executable, '-B', '-m', 'owner_worker.rollout', *common, 'install',
             '--receipt-file', str(bad_receipt), '--local-generation', self.second],
            cwd=SUP, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(install.returncode, 1)
        self.assertEqual(install.stderr.strip(), INVALID)
        self.assertFalse((state / 'owner-rollout-receipt.json').exists())


if __name__ == '__main__':
    unittest.main()
