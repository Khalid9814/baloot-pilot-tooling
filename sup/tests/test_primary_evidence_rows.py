"""Tests for pure primary evidence row authority helpers."""
import hashlib
import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence_parts import evidence

INDEX_PATH = ROOT / 'sup/primary_evidence_parts/index.py'
INDEX_SPEC = importlib.util.spec_from_file_location(
    'primary_evidence_parts.index', INDEX_PATH
)
index = importlib.util.module_from_spec(INDEX_SPEC)
INDEX_SPEC.loader.exec_module(index)


class PrimaryEvidenceRowsTests(unittest.TestCase):
    def row(self, pr=7, head='a' * 40, run='run-a', transcript='1' * 64,
            identity='2' * 64):
        row = {
            'pr': pr,
            'head': head,
            'run': run,
            'transcript_sha256': transcript,
            'identity_sha256': identity,
        }
        evidence.jsonschema.Draft202012Validator(evidence.ROW_SCHEMA).validate(row)
        return row

    def invalid_row(self, **changes):
        row = self.row()
        row.update(changes)
        return row

    def assert_invalid(self, row):
        with self.assertRaises(ValueError) as raised:
            index.row_key(row)
        self.assertEqual(str(raised.exception), 'invalid row')

    def test_row_key_requires_all_identity_fields(self):
        row = self.row()
        del row['run']
        self.assert_invalid(row)

    def test_row_key_returns_identity_tuple(self):
        self.assertEqual(
            index.row_key(self.row(pr=9, head='b' * 40, run='run-z')),
            (9, 'b' * 40, 'run-z'),
        )

    def test_row_validation_rejects_invalid_head(self):
        self.assert_invalid(self.invalid_row(head='A' * 40))
        self.assert_invalid(self.invalid_row(head='a' * 39))
        self.assert_invalid(None)

    def test_row_validation_rejects_parent_token(self):
        self.assert_invalid(self.invalid_row(run='run..bad'))

    def test_row_validation_rejects_bad_tuple_digests(self):
        self.assert_invalid(self.invalid_row(transcript_sha256='A' * 64))
        self.assert_invalid(self.invalid_row(identity_sha256='2' * 63))

    def test_row_validation_requires_exact_integer(self):
        self.assert_invalid(self.invalid_row(pr=True))
        self.assert_invalid(self.invalid_row(pr=7.0))

    def test_rows_for_pr_requires_exact_integer(self):
        for pr in (True, 7.0):
            with self.subTest(pr=pr), self.assertRaises(ValueError) as raised:
                index.rows_for_pr([self.row()], pr)
            self.assertEqual(str(raised.exception), 'invalid PR')

    def test_rows_for_pr_rejects_nonpositive_integer(self):
        for pr in (0, -1):
            with self.subTest(pr=pr), self.assertRaises(ValueError) as raised:
                index.rows_for_pr([self.row()], pr)
            self.assertEqual(str(raised.exception), 'invalid PR')

    def test_rows_for_pr_rejects_non_dict_row(self):
        with self.assertRaises(ValueError) as raised:
            index.rows_for_pr([None], 7)
        self.assertEqual(str(raised.exception), 'invalid row')

    def test_row_validation_rejects_extra_fields(self):
        row = self.row()
        row['extra'] = 'value'
        self.assert_invalid(row)

    def test_canonical_digest_ignores_input_order(self):
        rows = [self.row(pr=8), self.row(pr=7, run='run-b')]
        self.assertEqual(index.canonical_digest(rows), index.canonical_digest(rows[::-1]))

    def test_canonical_rows_sort_by_pr_head_and_run(self):
        rows = [
            self.row(pr=8, head='a' * 40, run='run-a', identity='1' * 64),
            self.row(pr=7, head='b' * 40, run='run-a', identity='9' * 64),
            self.row(pr=7, head='a' * 40, run='run-z', identity='1' * 64),
            self.row(pr=7, head='a' * 40, run='run-a', identity='9' * 64),
            self.row(pr=7, head='a' * 40, run='run-a', identity='1' * 64),
        ]
        expected = [
            self.row(pr=7, head='a' * 40, run='run-a', identity='1' * 64),
            self.row(pr=7, head='a' * 40, run='run-a', identity='9' * 64),
            self.row(pr=7, head='a' * 40, run='run-z', identity='1' * 64),
            self.row(pr=7, head='b' * 40, run='run-a', identity='9' * 64),
            self.row(pr=8, head='a' * 40, run='run-a', identity='1' * 64),
        ]
        self.assertEqual(index.canonical_rows(rows), expected)

    def test_canonical_digest_fixed_vector(self):
        row = self.row()
        raw = (
            b'[{"head":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",'
            b'"identity_sha256":"2222222222222222222222222222222222222222222222222222222222222222",'
            b'"pr":7,"run":"run-a",'
            b'"transcript_sha256":"1111111111111111111111111111111111111111111111111111111111111111"}]'
        )
        self.assertEqual(index.canonical_digest([row]), hashlib.sha256(raw).hexdigest())
        self.assertEqual(
            index.canonical_digest([row]),
            '2a56a60594530391429264740e66ac001ee171d29cfb810ae5a836f1442ca07a',
        )

    def test_rows_for_pr_is_scoped(self):
        rows = [self.row(pr=8), self.row(pr=7, run='run-b'), self.row()]
        self.assertEqual(index.rows_for_pr(rows, 7), [self.row(), self.row(run='run-b')])

    def test_merge_unions_disjoint_keys(self):
        merged, conflicts = index.merge_rows([self.row()], [self.row(run='run-b')])
        self.assertEqual(merged, [self.row(), self.row(run='run-b')])
        self.assertEqual(conflicts, [])

    def test_merge_sorts_union_across_inputs(self):
        local = [self.row(run='run-b')]
        incoming = [self.row(run='run-a')]
        merged, conflicts = index.merge_rows(local, incoming)
        self.assertEqual(merged, [self.row(run='run-a'), self.row(run='run-b')])
        self.assertEqual(conflicts, [])

    def test_merge_collapses_identical_key(self):
        merged, conflicts = index.merge_rows([self.row()], [self.row()])
        self.assertEqual(merged, [self.row()])
        self.assertEqual(conflicts, [])

    def test_merge_preserves_both_conflicting_rows(self):
        other = self.row(transcript='3' * 64)
        merged, conflicts = index.merge_rows([self.row()], [other])
        self.assertEqual(merged, [])
        self.assertEqual(conflicts, [[self.row(), other]])

    def test_conflicting_rows_are_not_acknowledged(self):
        conflict = self.row(transcript='3' * 64)
        merged, conflicts = index.merge_rows([self.row()], [conflict])
        self.assertEqual(merged, [])
        self.assertEqual(len(conflicts), 1)

    def test_conflict_pair_has_stable_order(self):
        left = self.row(transcript='3' * 64)
        right = self.row(transcript='4' * 64)
        first = index.merge_rows([left], [right])[1]
        second = index.merge_rows([right], [left])[1]
        self.assertEqual(first, second)

    def test_conflicts_are_sorted_by_key(self):
        low_head = self.row(head='a' * 40)
        low_head_other = self.row(head='a' * 40, transcript='3' * 64)
        high_head = self.row(head='b' * 40)
        high_head_other = self.row(head='b' * 40, transcript='4' * 64)
        merged, conflicts = index.merge_rows(
            [high_head, high_head_other],
            [low_head, low_head_other],
        )
        self.assertEqual(merged, [])
        self.assertEqual(
            conflicts,
            [[low_head, low_head_other], [high_head, high_head_other]],
        )

    def test_merge_retains_three_distinct_conflicting_rows(self):
        first = self.row(transcript='5' * 64)
        second = self.row(transcript='3' * 64)
        third = self.row(transcript='4' * 64)
        merged, conflicts = index.merge_rows([first, second], [third, second])
        self.assertEqual(merged, [])
        self.assertEqual(conflicts, [[second, third, first]])


if __name__ == '__main__':
    unittest.main()
