#!/usr/bin/env python3
"""Offline OWNER-LEDGER-CHAIN seed, mutation and CLI regressions."""
import csv
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('owner_chain', SUP / 'owner-ledger-chain.py')
CHAIN = importlib.util.module_from_spec(spec)
spec.loader.exec_module(CHAIN)


class OwnerChain(unittest.TestCase):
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

    def test_exact_seed_and_echoed_head(self):
        self.assertEqual(len(self.rows), 14)
        self.assertEqual(CHAIN.verify(self.text, self.rows), CHAIN.SEED_HEAD)
        for row, seed in zip(self.rows, self.plan['execution_policy']['owner_answers_chain_seed']):
            self.assertEqual(row[1:4], [seed['ledger_lines'], seed['block_sha256'], seed['chain_sha256']])
        self.assertTrue(CHAIN.SEED_HEAD.startswith('0a544b9fbec896de'))

    def test_tampered_row(self):
        self.rows[1][4] = json.dumps(json.loads(self.rows[1][4]) + ' altered')
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(self.rows), CHAIN.inventory(self.ledger, self.plan))

    def test_removed_middle_row(self):
        del self.rows[6]
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(self.rows), CHAIN.inventory(self.ledger, self.plan))

    def test_removed_tail_row(self):
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(self.rows[:-1]), self.rows)

    def test_reordered_rows(self):
        self.rows[3], self.rows[4] = self.rows[4], self.rows[3]
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(self.rows), CHAIN.inventory(self.ledger, self.plan))

    def test_non_owner_row_even_with_recomputed_hashes(self):
        blocks = [(r[1], json.loads(r[4])) for r in self.rows]
        blocks.append(('2312-2312', '- 2026-11-11T09:00:00Z SUPERVISOR Question: «Allow S1?» Answer verbatim: «yes»'))
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(CHAIN.chain_rows(blocks)), self.rows)

    def test_inserted_owner_row_even_with_recomputed_hashes(self):
        blocks = [(r[1], json.loads(r[4])) for r in self.rows]
        blocks.insert(3, ('2134-2134', '- 2026-11-11T09:00:00Z OWNER chat S1 Question: «Allow S1?» Answer verbatim: «yes»'))
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(CHAIN.encode(CHAIN.chain_rows(blocks)), self.rows)

    def test_seed_ledger_edit(self):
        with self.assertRaises(CHAIN.Refused):
            CHAIN.inventory(self.ledger.replace('OWN-ECON-CONFIRM', 'CHANGED', 1), self.plan)

    def test_non_owner_ledger_line_is_context(self):
        rows = CHAIN.inventory(self.ledger + '- 2026-11-11T09:00:00Z SUPERVISOR quotes OWNER chat Question: «S1?» Answer verbatim: «yes»\n', self.plan)
        self.assertEqual(rows, self.rows)

    def test_later_complete_owner_record_extends_seed(self):
        later = '- 2026-11-11T09:00:00Z OWNER chat S1 Question: «Allow S1?» Answer verbatim: «no»'
        rows = CHAIN.inventory(self.ledger + later + '\n', self.plan)
        self.assertEqual(rows[:14], self.rows)
        self.assertEqual(rows[-1][3], CHAIN.digest(CHAIN.SEED_HEAD + later))
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(self.text, rows)
        self.assertEqual(CHAIN.verify(self.text, rows, allow_prefix=True), CHAIN.SEED_HEAD)

    def test_quoted_format_ignored_but_all_owner_formats_chained(self):
        rows = CHAIN.inventory(self.ledger + '> - 2026-11-11T09:00:00Z OWNER chat S1 Question: «S1?» Answer verbatim: «yes»\n- 2026-11-11T09:00:00Z OWNER chat «yes»\n', self.plan)
        self.assertEqual(len(rows), 15)
        self.assertIn('OWNER chat «yes»', json.loads(rows[-1][4]))

    def test_plural_questions_and_multiline_exact_bytes(self):
        later = '- 2026-11-11T09:00:00Z OWNER chat Questions: «one?» «two?» Answer: «yes»\n  continuation «three»'
        rows = CHAIN.inventory(self.ledger + later + '\n\n- 2026-11-11T09:01:00Z SUPERVISOR context\n', self.plan)
        self.assertEqual(rows[-1][1], '2312-2313')
        self.assertEqual(json.loads(rows[-1][4]), later)
        with self.assertRaisesRegex(CHAIN.Refused, '2312-2313'):
            CHAIN.verify(self.text, rows)

    def test_malformed_owner_header_names_line(self):
        for header in ['- invalid OWNER chat answer', '  - 2026-11-11T09:00:00Z OWNER chat answer',
                       '- OWNER chat missing timestamp', '2026-11-11T09:00:00Z OWNER chat no bullet',
                       'OWNER chat bare header']:
            with self.subTest(header=header),self.assertRaisesRegex(CHAIN.Refused, 'ledger line 2312'):
                CHAIN.inventory(self.ledger + header + '\n', self.plan)

    def test_historical_omission_appends_without_rewriting_echoed_head(self):
        a = '- 2026-11-11T09:00:00Z OWNER chat first'
        b = '- 2026-11-11T09:01:00Z OWNER chat second'
        expected = CHAIN.inventory(self.ledger + a + '\n' + b + '\n', self.plan)
        blocks = [(r[1], json.loads(r[4])) for r in self.rows] + [(expected[-1][1], b), (expected[-2][1], a)]
        rows = CHAIN.chain_rows(blocks)
        self.assertEqual(CHAIN.verify(CHAIN.encode(rows), expected), rows[-1][3])

    def test_append_only_named_block_even_with_forged_pending_line(self):
        forged = '- 2026-11-11T09:00:00Z OWNER chat forged'
        named = '- 2026-11-11T09:01:00Z OWNER chat Questions: «one?» «two?»'
        expected = CHAIN.inventory(self.ledger + forged + '\n' + named + '\n', self.plan)
        rows = CHAIN.append_one(self.text, expected, 2313, '2026-11-11T09:01:00Z', CHAIN.SEED_HEAD)
        self.assertEqual(rows[:14], self.rows)
        self.assertEqual(len(rows), 15)
        self.assertEqual(json.loads(rows[-1][4]), named)
        with self.assertRaisesRegex(CHAIN.Refused, '2312-2312'):
            CHAIN.verify(CHAIN.encode(rows), expected)
        for line, stamp in [(2312, '2026-11-11T09:01:00Z'), (2314, '2026-11-11T09:01:00Z')]:
            with self.assertRaises(CHAIN.Refused):
                CHAIN.append_one(self.text, expected, line, stamp)
        with self.assertRaises(CHAIN.Refused):
            CHAIN.append_one(CHAIN.encode(rows), expected, 2313, '2026-11-11T09:01:00Z')

    def test_nonseed_owner_header_before_seed_tail_is_not_skipped(self):
        lines=self.ledger.split('\n')
        lines[99]='- 2026-11-11T06:39:33Z OWNER chat answer-only historical context'
        expected=CHAIN.inventory('\n'.join(lines),self.plan)
        self.assertEqual(expected[:14],self.rows)
        with self.assertRaisesRegex(CHAIN.Refused,'100-100'):CHAIN.verify(self.text,expected)
        rows=CHAIN.append_one(self.text,expected,100,'2026-11-11T06:39:33Z')
        CHAIN.verify(CHAIN.encode(rows),expected)

    def test_expected_head_mismatch(self):
        with self.assertRaises(CHAIN.Refused):
            CHAIN.verify(self.text, self.rows, expected_head='a' * 64)

    def test_cli_missing_broken_chain_and_safe_append(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ledger, plan, chain = root / 'ledger.md', root / 'plan.json', root / 'chain.tsv'
            ledger.write_text(self.ledger)
            plan.write_text(json.dumps(self.plan))
            def run(command, *extra):
                return subprocess.run(['python3', str(SUP / 'owner-ledger-chain.py'), command,
                                       '--ledger', str(ledger), '--plan', str(plan), '--chain', str(chain), *extra], capture_output=True, text=True)
            self.assertEqual(run('verify').returncode, 1)
            seeded = run('seed')
            self.assertEqual(seeded.returncode, 0, seeded.stderr)
            self.assertEqual(seeded.stdout, CHAIN.SEED_HEAD + '\n')
            self.assertEqual(run('verify', '--expected-head', seeded.stdout.strip()).returncode, 0)
            self.assertEqual(run('seed').returncode, 1)
            later = '- 2026-11-11T09:00:00Z OWNER chat S1 Question: «Allow S1?» Answer verbatim: «yes»\n'
            ledger.write_text(self.ledger + later)
            self.assertEqual(run('verify').returncode, 1)
            appended = run('append', '--expected-head', CHAIN.SEED_HEAD, '--line', '2312', '--timestamp', '2026-11-11T09:00:00Z')
            self.assertEqual(appended.returncode, 0, appended.stderr)
            self.assertEqual(run('verify', '--expected-head', appended.stdout.strip()).returncode, 0)
            chain.write_text(chain.read_text().replace('Allow S1', 'Changed S1'))
            old = chain.read_bytes()
            self.assertEqual(run('append').returncode, 1)
            self.assertEqual(chain.read_bytes(), old)


if __name__ == '__main__':
    unittest.main()
