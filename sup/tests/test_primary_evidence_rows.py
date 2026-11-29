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

    def test_row_validation_rejects_invalid_head(self):
        self.assert_invalid(self.invalid_row(head='A' * 40))

    def test_row_validation_rejects_parent_token(self):
        self.assert_invalid(self.invalid_row(run='run..bad'))

    def test_row_validation_rejects_bad_tuple_digests(self):
        self.assert_invalid(self.invalid_row(transcript='A' * 64))
        self.assert_invalid(self.invalid_row(identity='2' * 63))

    def test_row_validation_requires_exact_integer(self):
        self.assert_invalid(self.invalid_row(pr=True))
        self.assert_invalid(self.invalid_row(pr=7.0))

    def test_rows_for_pr_requires_exact_integer(self):
        for pr in (True, 7.0):
            with self.subTest(pr=pr), self.assertRaises(ValueError) as raised:
                index.rows_for_pr([self.row()], pr)
            self.assertEqual(str(raised.exception), 'invalid PR')

    def test_row_validation_rejects_extra_fields(self):
        row = self.row()
        row['extra'] = 'value'
        self.assert_invalid(row)

    def test_canonical_digest_ignores_input_order(self):
        rows = [self.row(pr=8), self.row(pr=7, run='run-b')]
        self.assertEqual(index.canonical_digest(rows), index.canonical_digest(rows[::-1]))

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


if __name__ == '__main__':
    unittest.main()
