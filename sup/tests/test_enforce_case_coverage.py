"""The approved plan's attributed cases must all have runnable author regressions."""
import hashlib
import importlib
import json
from pathlib import Path
import unittest


class PlanCaseInventory(unittest.TestCase):
    def test_all_attributed_cases_have_named_behavior_tests(self):
        raw=(Path(__file__).parent/'fixtures/ci0b/enforcement-acceptance-v53.json').read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),'b76c8111d0b2fd9fe37052f6e04e1731f8a4da4f27918471ffe1bb11faac40c4')
        plan=json.loads(raw);parts={'PILOT-ENFORCE-0B','PILOT-ENFORCE-0D','PILOT-ENFORCE-0E','PILOT-ENFORCE-0C'}
        expected={key.split('_')[0]:case['part'] for key,case in plan['execution_policy']['enforcement_acceptance'].items() if isinstance(case,dict) and case.get('part') in parts}
        mapping=json.loads((Path(__file__).resolve().parents[1]/'enforce-case-map.json').read_text())
        self.assertEqual({case:entry['part'] for case,entry in mapping.items()},expected)
        for entry in mapping.values():
            self.assertTrue(entry['positive_and_negative_tests'])
            for name in entry['positive_and_negative_tests']:
                module,class_,method=name.rsplit('.',2)
                self.assertTrue(callable(getattr(getattr(importlib.import_module(module),class_),method)))

    def test_receipt_pins_shared_approval_chain_ci_and_packet_guards(self):
        import sys
        root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root/'sup'))
        from plan_receipt import inventory
        pinned=set(inventory(root,[]))
        for name in ['ledger-approval-check.sh','owner-ledger-chain.py','checks-judge.sh','packet-hash.sh','packet-dryrun.sh','selftest.sh','enforce-case-map.json','merge_producer.py','merge_record.py','merge_independent.py']:
            self.assertIn(root/'sup'/name,pinned)
