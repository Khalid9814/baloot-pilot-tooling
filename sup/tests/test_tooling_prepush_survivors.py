"""Pin exact-text input digest behavior in pre-push receipts."""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / 'sup' / 'engine' / 'prepush_evidence.py'
spec = importlib.util.spec_from_file_location('prepush_survivors', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BASE = '1' * 40
TREE = '2' * 40
TEST_ID = 'sup.tests.test_tooling_prepush_survivors.PrepushSurvivors.test_input_digest_binds_exact_text'
TABLE = '| Mutation | Named killing test |\n|---|---|\n| MUT_A | ' + TEST_ID + ' |\n'
INPUT = json.dumps({'mutations': [
    {'id': 'MUT_A', 'path': 'sup/engine/prepush_evidence.py', 'old': 'old',
     'new': 'new', 'test': TEST_ID}], 'tests': ['sup.tests.test_tooling_prepush_survivors']})
RESULT = 'id | result\n-- | ------\nMUT_A | killed\n'


class PrepushSurvivors(unittest.TestCase):
    def test_input_digest_binds_exact_text(self):
        plain = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        for variant in (INPUT + '\n', '\n' + INPUT):
            with self.subTest(variant=variant[:1]):
                receipt = module.build(BASE, TREE, TABLE, variant, RESULT)
                self.assertNotEqual(receipt['input'], plain['input'])
                with self.assertRaises(ValueError) as caught:
                    module.verify(json.dumps(plain), BASE, TREE, TABLE, variant)
                self.assertEqual(str(caught.exception), 'prepush receipt stale: input')
