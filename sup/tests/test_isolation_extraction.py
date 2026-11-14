"""Extraction proof complements, never replaces, hosted isolation regressions."""
from pathlib import Path
import unittest
from sup.checks.function_extraction import verify as functions
from sup.checks.owner_telegram_extraction import verify as methods
from sup.tests import test_isolation as fixture
from sup.tests.test_plan_enforcement import PN,SUP


class IsolationExtraction(unittest.TestCase):
    def test_evidence_constants_remain_on_public_fixture(self):
        self.assertIn('openat(',fixture.EvidenceTests.PIPE_REOPEN)
        self.assertIn('+++ exited with 0 +++',fixture.EvidenceTests.EXITING_THREAD)

    def test_launcher_function_and_existing_test_bodies_are_preserved(self):
        root=Path(__file__).resolve().parents[2]
        self.assertEqual(functions(root,'sup/isolate.py','sup/isolate_parts/extraction.json'),17)
        self.assertEqual(methods(root,'sup/isolate_parts/test-extraction.json'),
                         dict(PolicyTests=16,EvidenceTests=32,RuntimeTests=10,PublicationFlowTests=6))

    def test_original_public_discovery_classes_remain(self):
        for cls in (fixture.PolicyTests,fixture.EvidenceTests,fixture.RuntimeTests,fixture.PublicationFlowTests):
            names=unittest.defaultTestLoader.getTestCaseNames(cls)
            self.assertEqual(len(names),len(set(names)))
            self.assertTrue(all(cls(n).id().endswith('.'+cls.__name__+'.'+n) for n in names))

    def test_legacy_receipt_covers_extracted_isolation_closure(self):
        declared={p.relative_to(PN.PILOT).as_posix() if p.is_relative_to(PN.PILOT)
                  else p.relative_to(SUP.parent).as_posix() for p in PN.RECEIPT_FILES}
        actual={p.relative_to(SUP.parent).as_posix() for p in (SUP/'isolate_parts').glob('*.py')}
        self.assertTrue(actual<=declared)
