"""Static watchdog ordering and original health/detector bodies."""
import ast
import hashlib
import json
from pathlib import Path
import re
import unittest
from sup.checks.function_extraction import verify

ROOT=Path(__file__).resolve().parents[2]


class HealthExtraction(unittest.TestCase):
    def test_original_function_bodies_and_signatures_are_preserved(self):
        self.assertEqual(verify(ROOT,'watchdog.py','sup/watchdog_parts/extraction.json'),10)
        self.assertEqual(verify(ROOT,'sup/health_invariants.py','sup/health_parts/extraction.json'),26)

    def test_cycling_body_is_only_dedented_and_dependency_qualified(self):
        # Retain the original lift proof independently of later reviewed policy.
        raw=(ROOT/'sup/watchdog_parts/history/cycling.py.before').read_bytes()
        fn=next(n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef))
        body=b''.join(raw.splitlines(keepends=True)[fn.body[0].lineno-1:fn.end_lineno])
        body=re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]",rb'\1',body)
        record=json.loads((ROOT/'sup/watchdog_parts/detector-lift.json').read_bytes())
        self.assertEqual(hashlib.sha256(body).hexdigest(),record['lifted_body_sha256'])
        original=b''.join(b'    '+line if line.strip() else line for line in body.splitlines(keepends=True))
        self.assertEqual(hashlib.sha256(original).hexdigest(),record['original_body_sha256'])

    def test_current_cycling_body_matches_explicit_reviewed_behavior_revision(self):
        raw=(ROOT/'sup/watchdog_parts/cycling.py').read_bytes()
        fn=next(n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef))
        body=b''.join(raw.splitlines(keepends=True)[fn.body[0].lineno-1:fn.end_lineno])
        body=re.sub(rb"_module_context\['([A-Za-z_][A-Za-z_0-9]*)'\]",rb'\1',body)
        certificate=json.loads((ROOT/'sup/watchdog_parts/extraction.json').read_bytes())
        record=next(r for r in certificate['functions'] if r['name']=='cycling_detector')
        self.assertTrue(record['behavior_reason'].strip())
        self.assertEqual(hashlib.sha256(body).hexdigest(),record['behavior_body_sha256'])
        original=json.loads((ROOT/'sup/watchdog_parts/detector-lift.json').read_bytes())
        self.assertEqual(record['body_sha256'],original['lifted_body_sha256'])
        proof=json.loads((ROOT/'sup/watchdog_parts/history/cycling.provenance.json').read_bytes())
        self.assertEqual(hashlib.sha256((ROOT/proof['retained_path']).read_bytes()).hexdigest(),proof['sha256'])

    def test_all_detector_slots_keep_original_order_and_deadline_envelope(self):
        tree=ast.parse((ROOT/'watchdog.py').read_bytes())
        calls=sorted((n for n in ast.walk(tree) if isinstance(n,ast.Call)
                      and isinstance(n.func,ast.Name) and n.func.id=='checkpoint'),key=lambda n:n.lineno)
        self.assertEqual([n.args[0].value for n in calls],[1,5,6,7,10,11,13,17,2,3,4,8,9,12,14,15,16])
        block=next(n for n in ast.walk(tree) if isinstance(n,ast.Try) and n.body
                   and isinstance(n.body[0],ast.Expr) and ast.dump(n.body[0].value)==ast.dump(calls[10]))
        self.assertEqual(ast.unparse(block.body[1]),'cycling_detector()')
        self.assertTrue(block.handlers)
        self.assertEqual(ast.unparse(block.orelse[0]),"detector_completed('watchdog-detector-4')")
