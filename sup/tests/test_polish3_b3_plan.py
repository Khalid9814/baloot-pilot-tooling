"""Malformed plan shapes use the real CLI diagnostic/action boundary (G125)."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests import test_plan_enforcement as fixture
PN = fixture.PN
ROOT = Path(__file__).resolve().parents[2]

class PlanShape(unittest.TestCase):
    def test_G125_valid_policy_including_approved_v53_loads(self):
        # No authority/source/decision is changed by shape validation.
        plan = PN.load_plan('/home/khalid/work/codex-tasks/master-plan.json')
        self.assertEqual(plan['version'], 'v53')
        self.assertIsInstance(plan['execution_policy'], dict)

    def test_G125_wrong_nested_shapes_publish_fixture_local_errors(self):
        cases = [({'execution_policy': []}, 'execution_policy'),
                 ({'execution_policy': None}, 'execution_policy'),
                 ({'authority': []}, 'authority'),
                 ({'execution_policy': {'file_budgets': []}}, 'file_budgets'),
                 ({'slice': {'dependency_kinds': []}}, 'dependency_kinds'),
                 ({'slice': {'path_growth': []}}, 'path_growth'),
                 ({'slice': {'lock_files': 'abc'}}, 'lock_files'),
                 ({'slice': {'expected_files': [42]}}, 'expected_files'),
                 ({'slice': {'depends_on': {'S0': True}}}, 'depends_on'),
                 ({'slice': {'objective': []}}, 'objective')]
        for changes, field in cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); state=root/'state'; path=root/'plan.json'
                plan=json.loads((ROOT/'sup/tests/fixtures/plan-selection.json').read_text())
                if 'slice' in changes: plan['slices'][0].update(changes['slice'])
                else: plan.update(changes)
                path.write_text(json.dumps(plan))
                result=subprocess.run(['python3','-B',str(ROOT/'sup/plan-next.py'),'--slice-id','--plan',str(path),'--state',str(state)],capture_output=True,text=True,timeout=10,
                    env={**os.environ,'PYTHONPYCACHEPREFIX':str(root/'pycache')})
                self.assertEqual((result.returncode,result.stdout),(2,'NO_TASK\n'),result.stderr)
                self.assertIn('Fatal: plan shape at',result.stderr)
                self.assertIn(field,result.stderr)
                self.assertNotIn('Traceback',result.stderr)
                action=json.loads((state/'plan-next-action.json').read_text())
                self.assertEqual(action['details']['result'],'ERROR')
                self.assertIn(field,action['reason'])
