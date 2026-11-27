"""Origin-aware OWNER chain compatibility and freshness regressions."""
import csv
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
spec = importlib.util.spec_from_file_location('chain_origin', SUP / 'owner-ledger-chain.py')
CHAIN = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CHAIN)
channel_spec = importlib.util.spec_from_file_location('owner_channel_origin', SUP / 'owner_channel.py')
CHANNEL = importlib.util.module_from_spec(channel_spec)
channel_spec.loader.exec_module(CHANNEL)


class ChainOrigin(unittest.TestCase):
    def setUp(self):
        fixture = json.loads((SUP / 'tests/fixtures/owner-chain-seed.json').read_text())
        self.plan = {'execution_policy': {'owner_answers_chain_seed': fixture['manifest']}}
        lines = [''] * 2311
        for record in fixture['blocks']:
            start, end = map(int, record['ledger_lines'].split('-'))
            lines[start - 1:end] = record['block'].split('\n')
        self.ledger = '\n'.join(lines) + '\n'
        self.rows = CHAIN.inventory(self.ledger, self.plan)
        self.text = CHAIN.encode(self.rows)

    def test_origin_helpers_match_literal_legacy_central_worker_values(self):
        for row, expected in [(['1', '1-1', 'a', 'b', '{}'], 'legacy'),
                              (['1', '1-1', 'a', 'b', '{}', 'central'], 'central'),
                              (['1', '1-1', 'a', 'b', '{}', 'worker'], 'worker')]:
            with self.subTest(expected=expected):
                self.assertEqual(CHAIN.row_origin(row), expected)
                self.assertEqual(CHANNEL._row_origin(row), expected)
        for row in [[], ['1'] * 4, ['1'] * 7, ['1', '1-1', 'a', 'b', '{}', 'elsewhere']]:
            with self.subTest(row=row):
                with self.assertRaisesRegex(CHAIN.Refused, 'invalid owner chain row'):
                    CHAIN.row_origin(row)
                with self.assertRaisesRegex(ValueError, 'invalid owner chain row'):
                    CHANNEL._row_origin(row)

    def test_five_column_header_refuses_six_column_row(self):
        text = CHAIN.encode(self.rows)
        parsed = list(csv.reader(io.StringIO(text), delimiter='\t'))
        parsed[1].append('worker')
        out = io.StringIO(newline='')
        writer = csv.writer(out, delimiter='\t', lineterminator='\n')
        writer.writerows(parsed)
        with self.assertRaises(CHAIN.Refused):
            CHAIN.decode(out.getvalue())

    def test_all_legacy_chain_encodes_byte_identical(self):
        self.assertEqual(CHAIN.encode(self.rows), self.text)
        self.assertTrue(self.text.startswith('\t'.join(CHAIN.COLUMNS) + '\n'))

    def test_worker_origin_is_written_and_chain_verified(self):
        tail = '- 2026-11-11T09:00:00Z OWNER chat worker'
        expected = CHAIN.inventory(self.ledger + tail + '\n', self.plan)
        rows = CHAIN.append_one(self.text, expected, 2312, '2026-11-11T09:00:00Z',
                                CHAIN.SEED_HEAD, origin='worker')
        self.assertEqual(rows[-1][5], 'worker')
        encoded = CHAIN.encode(rows)
        self.assertEqual(CHAIN.decode(encoded), rows)

    def test_worker_origin_cannot_be_forged_central(self):
        blocks = [(row[1], json.loads(row[4])) for row in self.rows[:-1]]
        blocks.append((self.rows[-1][1], json.loads(self.rows[-1][4]), 'worker'))
        rows = CHAIN.chain_rows(blocks)
        rows[-1][5] = 'central'
        with self.assertRaises(CHAIN.Refused):
            CHAIN.decode(CHAIN.encode(rows))
        rows[-1][4] = json.dumps(json.loads(rows[-1][4]) + ' changed')
        with self.assertRaises(CHAIN.Refused):
            CHAIN.decode(CHAIN.encode(rows))

    def test_append_preserves_prior_serialized_rows(self):
        later = '- 2026-11-11T09:00:00Z OWNER chat worker'
        expected = CHAIN.inventory(self.ledger + later + '\n', self.plan)
        first = CHAIN.append_one(self.text, expected, 2312, '2026-11-11T09:00:00Z',
                                 CHAIN.SEED_HEAD, origin='worker')
        first_text = CHAIN.encode(first)
        later = '- 2026-11-11T09:01:00Z OWNER chat central'
        expected = CHAIN.inventory(self.ledger +
                                   '- 2026-11-11T09:00:00Z OWNER chat worker\n' +
                                   later + '\n', self.plan)
        appended = CHAIN.append_one(first_text, expected, 2313, '2026-11-11T09:01:00Z',
                                    first[-1][3], origin='central')
        prior_rows = first_text.splitlines()[1:]
        self.assertEqual(appended[:len(first)], first)
        self.assertEqual(CHAIN.encode(appended).splitlines()[1:1 + len(prior_rows)], prior_rows)
        CHAIN.verify(CHAIN.encode(appended), expected)

    def test_checkpoint_file_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory) / 'ledger.md'
            chain = Path(directory) / 'chain.tsv'
            checkpoint = Path(directory) / 'checkpoint.json'
            ledger.write_text(self.ledger)
            chain.write_text(self.text)
            expected = CHAIN.inventory(ledger.read_text(), self.plan)
            head = CHAIN.verify(chain.read_text(), expected)
            CHAIN.record_checkpoint(checkpoint, head, 'echo:review-round-1')
            self.assertEqual(CHAIN.checkpoint_head(checkpoint), head)

    def test_omitted_origin_keeps_legacy_append_behavior(self):
        later = '- 2026-11-11T09:00:00Z OWNER chat old'
        expected = CHAIN.inventory(self.ledger + later + '\n', self.plan)
        appended = CHAIN.append_one(self.text, expected, 2312, '2026-11-11T09:00:00Z')
        self.assertEqual(len(appended[-1]), 5)
        self.assertEqual(CHAIN.encode(appended).splitlines()[0], '\t'.join(CHAIN.COLUMNS))

    def test_mixed_width_decode_and_verify(self):
        rows = [list(row) for row in self.rows]
        rows[-1] = rows[-1][:5]
        text = CHAIN.encode(rows)
        self.assertEqual(CHAIN.decode(text), rows)
        self.assertEqual(CHAIN.verify(text, self.rows), rows[-1][3])

    def test_invalid_origin_and_width_refuse(self):
        with self.assertRaises(CHAIN.Refused):
            CHAIN.chain_rows([(self.rows[-1][1], json.loads(self.rows[-1][4]), 'invalid')])
        source = CHAIN.encode(CHAIN.chain_rows([(row[1], json.loads(row[4]))
                                               for row in self.rows[:-1]] +
                                              [(self.rows[-1][1], json.loads(self.rows[-1][4]), 'worker')]))
        rows = list(csv.reader(io.StringIO(source), delimiter='\t'))
        rows[1].append('extra')
        output = io.StringIO(newline='')
        csv.writer(output, delimiter='\t', lineterminator='\n').writerows(rows)
        with self.assertRaises(CHAIN.Refused):
            CHAIN.decode(output.getvalue())

    def test_appended_forged_central_row_after_checkpoint_refuses(self):
        self.assertEqual(hashlib.sha256(self.text.encode()).hexdigest(),
                         hashlib.sha256(CHAIN.encode(self.rows).encode()).hexdigest())
        # A six-column row after a valid echoed head is rejected by selected-row freshness.
        from plan_owner import Owner
        tail = '- 2026-11-11T09:00:00Z OWNER chat central'
        expected = CHAIN.inventory(self.ledger + tail + '\n', self.plan)
        rows = CHAIN.append_one(self.text, expected, 2312, '2026-11-11T09:00:00Z',
                                CHAIN.SEED_HEAD, origin='central')
        owner = Owner(self.plan, lambda: self.ledger + tail + '\n',
                      lambda: CHAIN.encode(rows), expected_head=CHAIN.SEED_HEAD)
        with self.assertRaises(ValueError):
            owner.blocks(('2026-11-11T09:00:00Z', 2312))

    def test_block_refuses_central_evidence_newer_than_echoed_checkpoint(self):
        from plan_owner import Owner
        tail = '- 2026-11-11T09:00:00Z OWNER chat central'
        expected = CHAIN.inventory(self.ledger + tail + '\n', self.plan)
        rows = CHAIN.append_one(self.text, expected, 2312, '2026-11-11T09:00:00Z',
                                CHAIN.SEED_HEAD, origin='central')
        owner = Owner(self.plan, lambda: self.ledger + tail + '\n',
                      lambda: CHAIN.encode(rows), expected_head=CHAIN.SEED_HEAD)
        with self.assertRaisesRegex(
                ValueError, 'selected owner evidence is newer than echoed checkpoint'):
            owner.block('ledger:2026-11-11T09:00:00Z#L2312')


if __name__ == '__main__':
    unittest.main()
