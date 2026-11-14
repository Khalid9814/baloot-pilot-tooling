"""An empty finding list is not a proof of completed inspection (F04)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packet_dryrun_verdict import classify
from packet_receipt import encode, validate, canonical, digest

PACKET = 'TASK_CODE: F04\nEXPECTED_FILES: src/a.py\n'


class ScopeCompleteness(unittest.TestCase):
    def classify(self, model):
        with tempfile.TemporaryDirectory() as root:
            return classify(json.dumps(model), PACKET, root)

    def model(self, **changes):
        return dict(dict(version=2, complete=True, blockers=[], findings=[], notes=[]), **changes)

    def report(self, **changes):
        return dict(dict(version=2, complete=True, blockers=[], verdict='SCOPE_OK',
                         expected_files=['src/a.py'], gaps=[], notes=[]), **changes)

    def encode(self, report):
        return json.loads(encode('a'*64, PACKET, '2026-11-14T00:00:00Z', report, 'b'*40))

    def test_legacy_incomplete_notes_never_become_scope_ok(self):
        model = dict(version=1, findings=[], notes=['Inspection incomplete: repository rules could not be read.'])
        with self.assertRaises(ValueError):
            self.classify(model)

    def test_only_explicit_boolean_completion_with_no_blockers_can_pass(self):
        for value in (False, None, 0, 1, 'true'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.classify(self.model(complete=value))
        for blockers in (['Could not read AGENTS.md'], 'none', None):
            with self.subTest(blockers=blockers), self.assertRaises(ValueError):
                self.classify(self.model(blockers=blockers))
        self.assertTrue(self.classify(self.model())['complete'])

    def test_missing_completion_or_blockers_is_not_inferred(self):
        for key in ('complete', 'blockers'):
            model = self.model(); del model[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.classify(model)

    def test_legacy_report_cannot_be_promoted_to_complete_receipt(self):
        report = dict(version=1, verdict='SCOPE_OK', expected_files=['src/a.py'], gaps=[],
                      notes=[dict(note='Inspection incomplete', reason='review note')])
        with self.assertRaises(ValueError):
            self.encode(report)

    def test_receipt_requires_completion_proof_even_when_called_directly(self):
        for change in ({'complete': False}, {'complete': 1}, {'blockers': ['missing rule']}, {'version': 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.encode(self.report(**change))

    def test_bound_receipt_roundtrip_preserves_positive_inspection_proof(self):
        report = self.classify(self.model(notes=['All required inputs inspected.']))
        receipt = self.encode(report)
        self.assertEqual(receipt['version'], 2)
        self.assertIs(receipt['complete'], True)
        self.assertEqual(receipt['report'], report)
        self.assertEqual(validate(receipt, 'a'*64, PACKET), receipt)

    def test_outer_flag_and_rehashed_report_cannot_hide_incomplete_inspection(self):
        receipt = self.encode(self.report())
        receipt['report']['complete'] = False
        receipt['report_sha256'] = digest(canonical(receipt['report']))
        with self.assertRaises(ValueError):
            validate(receipt, 'a'*64, PACKET)

    def test_historical_receipts_require_fresh_inspection(self):
        receipt = self.encode(self.report())
        receipt['version'] = 1
        with self.assertRaises(ValueError):
            validate(receipt, 'a'*64, PACKET)


if __name__ == '__main__':
    unittest.main()
