"""All retained large-suite methods, fields and discovery identities survive."""
from pathlib import Path
import unittest
from sup.checks.owner_telegram_extraction import verify
from sup.tests import test_fix4_a_sync as sync
from sup.tests import test_plan_enforcement as enforcement
from sup.tests import test_plan_remedy as remedy


class RemainingExtraction(unittest.TestCase):
    def test_all_method_bytes_and_class_fields_are_certified(self):
        result=verify(Path(__file__).resolve().parents[2],
                      'sup/tests/support/remaining/extraction.json')
        self.assertEqual(result,dict(StateSync=14,EvidenceCustodySync=10,ShellSync=14,
                                     UnholdSync=6,CaseA_PacketAdmission=12,CaseB_Dependencies=15,RemedyTests=45))

    def test_public_discovery_and_enforcement_inheritance_remain(self):
        for cls in (sync.StateSync,sync.EvidenceCustodySync,sync.ShellSync,sync.UnholdSync,
                    enforcement.CaseA_PacketAdmission,enforcement.CaseB_Dependencies,remedy.RemedyTests):
            names=unittest.defaultTestLoader.getTestCaseNames(cls)
            self.assertEqual(len(names),len(set(names)))
            self.assertTrue(all(cls(n).id().endswith('.'+cls.__name__+'.'+n) for n in names))
        self.assertTrue(issubclass(enforcement.CaseB_Dependencies,enforcement.Base))
