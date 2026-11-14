"""Verify one connected runner and unchanged seam orchestration without running it."""
import ast
import hashlib
import json
from pathlib import Path
import unittest
from sup.checks.owner_telegram_extraction import verify

ROOT=Path(__file__).resolve().parents[2]


class E2EExtraction(unittest.TestCase):
    def test_all_scenario_methods_and_fields_keep_original_bytes(self):
        self.assertEqual(verify(ROOT,'sup/tests/e2e/parts/extraction.json'),{'Scenario':37})

    def test_single_main_keeps_connected_sequence_exactly(self):
        raw=(ROOT/'sup/tests/e2e/run.py').read_bytes();tree=ast.parse(raw)
        mains=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main']
        self.assertEqual(len(mains),1)
        main=mains[0]
        body=b''.join(raw.splitlines(keepends=True)[main.lineno-1:main.end_lineno])
        record=json.loads((ROOT/'sup/tests/e2e/parts/extraction.json').read_bytes())
        self.assertEqual(hashlib.sha256(body).hexdigest(),record['main_sha256'])
        assignment=next(n for n in main.body if isinstance(n,ast.Assign)
                        and any(isinstance(t,ast.Name) and t.id=='seams' for t in n.targets))
        names=[n.elts[0].value for n in assignment.value.elts]
        self.assertEqual(len(names),26)
        self.assertEqual(len(names),len(set(names)))
        self.assertEqual(names[0],'fixture-and-egress')
        self.assertEqual(names[-1],'owner-question-tap-apply-release')
