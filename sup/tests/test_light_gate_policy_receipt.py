"""Public receipt API tests against real chain-backed owner evidence."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from light_gate_policy import QUESTION, resolve_receipt
from plan_owner import Owner
from plan_records import sha
from sup.tests import owner_fixture


class LightGateReceiptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.yes = self.block('نعم')

    @staticmethod
    def block(answer):
        return (
            '- 2026-11-12T00:00:00Z OWNER chat LIGHT-GATE Question: «'
            + QUESTION
            + '» Answer verbatim: «'
            + answer
            + '»'
        )

    def owner(self, extra=None):
        appended = self.yes if extra is None else extra
        path = self.root / str(len(list(self.root.iterdir())))
        path.mkdir()
        owner_fixture.write(path, appended + '\n')
        plan = json.loads((path / 'plan.json').read_text())
        ledger = path / 'ledger'
        chain = path / 'chain.tsv'
        return Owner(plan, ledger.read_text, chain.read_text)

    def test_receipt_allowed_and_refused_owner_decisions(self):
        allowed = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'fix (TASK)', []
        )
        refused = resolve_receipt(
            self.owner(self.block('لا')), 'worker', 'TASK', 'fix (TASK)', []
        )
        self.assertTrue(allowed.authorized)
        self.assertFalse(refused.authorized)
        self.assertEqual(allowed.exclusions, ())
        self.assertTrue(allowed.exclusions_available)
        self.assertEqual(allowed.author, 'worker')
        self.assertEqual(allowed.code, 'TASK')
        self.assertEqual(allowed.title, 'fix (TASK)')
        self.assertEqual(len(allowed.key), 64)

    def test_receipt_tracks_authority_change(self):
        affirmative = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'fix (TASK)', []
        )
        revoked = resolve_receipt(
            self.owner(self.block('لا')), 'worker', 'TASK', 'fix (TASK)', []
        )
        self.assertTrue(affirmative.authorized)
        self.assertFalse(revoked.authorized)
        self.assertNotEqual(affirmative.key, revoked.key)

    def test_receipt_binds_exclusion_result(self):
        owner = self.owner()
        included = resolve_receipt(owner, 'worker', 'TASK', 'fix (TASK)', [])
        excluded = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', ['TASK']
        )
        self.assertTrue(included.authorized)
        self.assertFalse(excluded.authorized)
        self.assertNotEqual(included.key, excluded.key)

    def test_receipt_distinguishes_unavailable_exclusions(self):
        owner = self.owner()
        empty = resolve_receipt(owner, 'worker', 'TASK', 'fix (TASK)', [])
        unavailable = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', None
        )
        self.assertTrue(empty.authorized)
        self.assertFalse(unavailable.authorized)
        self.assertTrue(empty.exclusions_available)
        self.assertFalse(unavailable.exclusions_available)
        self.assertIsNone(unavailable.exclusions)

    def test_receipt_key_changes_with_author(self):
        owner = self.owner()
        baseline = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', []
        )
        changed_author = resolve_receipt(
            owner, 'other-worker', 'TASK', 'fix (TASK)', []
        )
        self.assertNotEqual(baseline.key, changed_author.key)

    def test_receipt_key_changes_with_code(self):
        owner = self.owner()
        baseline = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', []
        )
        changed_code = resolve_receipt(
            owner, 'worker', 'OTHER', 'fix (TASK)', []
        )
        self.assertNotEqual(baseline.key, changed_code.key)

    def test_receipt_key_changes_with_subject(self):
        owner = self.owner()
        baseline = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', []
        )
        changed_title = resolve_receipt(
            owner, 'worker', 'TASK', 'updated fix (TASK)', []
        )
        self.assertNotEqual(baseline.key, changed_title.key)

    def test_receipt_key_changes_with_exclusions(self):
        owner = self.owner()
        first = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', ['OTHER']
        )
        changed = resolve_receipt(
            owner, 'worker', 'TASK', 'fix (TASK)', ['ANOTHER']
        )
        self.assertTrue(first.authorized)
        self.assertTrue(changed.authorized)
        self.assertNotEqual(first.key, changed.key)

    def test_unrelated_owner_append_preserves_receipt_key(self):
        base = self.owner()
        extra = '- 2026-11-12T00:01:00Z OWNER chat unrelated context'
        extended = self.owner(self.yes + '\n' + extra)
        first = resolve_receipt(
            base, 'worker', 'TASK', 'fix (TASK)', []
        )
        second = resolve_receipt(
            extended, 'worker', 'TASK', 'fix (TASK)', []
        )
        self.assertTrue(first.authorized)
        self.assertTrue(second.authorized)
        self.assertEqual(first.key, second.key)

    def test_receipt_key_is_canonical_and_deterministic(self):
        receipt = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'fix (TASK)', ['OTHER']
        )
        value = dict(
            author='worker',
            code='TASK',
            title='fix (TASK)',
            exclusions=('OTHER',),
            authorized=True,
        )
        expected = sha(
            json.dumps(
                value,
                sort_keys=True,
                separators=(',', ':'),
                allow_nan=False,
            ).encode('utf-8')
        )
        self.assertEqual(receipt.key, expected)
        repeated = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'fix (TASK)', ['OTHER']
        )
        self.assertEqual(receipt.key, repeated.key)

    def test_receipt_key_encodes_unicode_as_utf8(self):
        receipt = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'إصلاح (TASK)', []
        )
        value = dict(
            author='worker',
            code='TASK',
            title='إصلاح (TASK)',
            exclusions=(),
            authorized=True,
        )
        expected = sha(
            json.dumps(
                value,
                sort_keys=True,
                separators=(',', ':'),
                allow_nan=False,
            ).encode('utf-8')
        )
        self.assertEqual(receipt.key, expected)

    def test_receipt_uses_one_authority_snapshot(self):
        real = self.owner()
        revoked = self.owner(self.block('لا'))

        class SnapshotOwner:
            def __init__(self):
                self.calls = 0
                self.changed = False

            def blocks(self):
                self.calls += 1
                source = revoked if self.changed else real
                blocks = source.blocks()
                if self.calls == 1:
                    self.changed = True
                return blocks

            def block(self, reference):
                return real.block(reference)

        wrapped = SnapshotOwner()
        receipt = resolve_receipt(
            wrapped, 'worker', 'TASK', 'fix (TASK)', []
        )
        self.assertEqual(wrapped.calls, 1)
        self.assertTrue(receipt.authorized)
        expected = resolve_receipt(
            real, 'worker', 'TASK', 'fix (TASK)', []
        )
        self.assertEqual(receipt.key, expected.key)

    def test_receipt_propagates_owner_errors_unchanged(self):
        errors = (ValueError('bad chain'), OSError('unreadable'), KeyError('owner'))

        class BrokenOwner:
            def __init__(self, error):
                self.error = error

            def blocks(self):
                raise self.error

        for error in errors:
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)) as caught:
                    resolve_receipt(
                        BrokenOwner(error), 'worker', 'TASK', 'fix (TASK)', []
                    )
                self.assertIs(caught.exception, error)

    def test_receipt_is_immutable(self):
        receipt = resolve_receipt(
            self.owner(), 'worker', 'TASK', 'fix (TASK)', []
        )
        with self.assertRaises(AttributeError):
            receipt.authorized = False


if __name__ == '__main__':
    unittest.main()
