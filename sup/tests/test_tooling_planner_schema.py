"""Planner prompt field types stay aligned with plan validation."""
import importlib.util
from pathlib import Path
import unittest

MODULE = Path(__file__).resolve().parents[1] / 'engine' / 'tooling_pilot.py'
spec = importlib.util.spec_from_file_location('tooling_pilot_schema_test', MODULE)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


class PlannerSchema(unittest.TestCase):
    def test_schema_states_each_key_type_and_constraint(self):
        schema = pilot._admission.planner_schema()
        contracts = (
            f'- files: nonempty array of 1 to {pilot.MAX_ITEMS} unique strings',
            '- approach: nonempty string;',
            '- reuse: nonempty string',
            f'- tests: nonempty array of 1 to {pilot.MAX_ITEMS} nonempty strings',
            f'- "library_admission": nonempty array of 1 to {pilot.MAX_ITEMS} strings',
        )
        for contract in contracts:
            with self.subTest(contract=contract):
                self.assertIn(contract, schema)
        self.assertIn('exact, safe, repository-relative path', schema)
        self.assertIn('from the issue Allowed files list', schema)
        self.assertIn('proposed test command or test name', schema)
        self.assertIn('admission row in one of the formats below', schema)
        self.assertIn(f'{pilot.MAX_FIELD} characters', schema)
        self.assertIn(f'at most {pilot.MAX_RENDERED} characters', schema)

    def test_schema_contract_and_issue_493_shape_against_real_validator(self):
        schema = pilot._admission.planner_schema()
        self.assertIn('- approach: nonempty string;', schema)
        self.assertIn('- reuse: nonempty string naming existing code/library, or saying none;', schema)
        plan = {
            'files': ['a.py'],
            'approach': 'repair with existing validation',
            'reuse': 'existing validator',
            'tests': ['python3.12 -m unittest sup.tests.test_tooling_pilot_plan'],
            'library_admission': ['none | no generic logic is added'],
        }
        normalized = pilot.normalize(plan, ['a.py'])
        self.assertEqual(normalized['approach'], plan['approach'])
        for key in ('approach', 'reuse'):
            malformed = dict(plan)
            malformed[key] = ['array value']
            with self.subTest(key=key), self.assertRaisesRegex(
                    ValueError, '^' + key + ' must be a nonempty string$'):
                pilot.normalize(malformed, ['a.py'])
