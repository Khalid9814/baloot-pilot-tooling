"""Library admission plan and helper contracts."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / 'engine' / 'tooling_pilot.py'
spec = importlib.util.spec_from_file_location('tooling_admission', MODULE)
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


class LibraryAdmission(unittest.TestCase):
    allowed = ['a.py']
    standard = 'Plan | json | json.loads | Python 3.12.16 Library Reference, json, checked 2026-11-23 | a.py'
    package = 'Render | markdown-it-py@3.0.0 | MarkdownIt | API docs, 3.0.0, checked 2026-11-23 | a.py'

    def plan(self, rows=None):
        return {'files': ['a.py'], 'approach': 'reuse', 'reuse': 'stdlib', 'tests': ['test'],
                'library_admission': rows if rows is not None else [self.standard]}

    def test_valid_stdlib_package_exception_and_none_are_preserved(self):
        exception = 'exception | need | candidates do not cover need | cited spec | edge and bypass tests'
        for row in ([self.standard], [self.package], [exception], ['none | no generic logic is added']):
            with self.subTest(row=row):
                self.assertEqual(pilot.normalize(self.plan(row), self.allowed)['library_admission'], row)

    def test_plan_without_library_admission_refuses_before_writer(self):
        value = self.plan()
        del value['library_admission']
        with self.assertRaisesRegex(ValueError, '^plan library admission missing$'):
            pilot.normalize(value, self.allowed)

    def test_malformed_admission_rows_refuse(self):
        malformed = [[], ['x | y'], ['Plan | json || doc | file'],
                     ['none | reason', self.standard], ['x\ny | z'], ['x | y | z | `f` | q']]
        for rows in malformed:
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, 'plan library admission malformed'):
                pilot.normalize(self.plan(rows), self.allowed)

    def test_unknown_or_wrong_version_library_refuses(self):
        for provider in ('made-up@1.0', 'jsonschema@4.10.2', 'jsonschema'):
            row = f'Need | {provider} | api | docs | a.py'
            with self.subTest(provider=provider), self.assertRaisesRegex(
                    ValueError, '^plan library not admitted\\nDEPENDENCY_REQUEST: '):
                pilot.normalize(self.plan([row]), self.allowed)

    def test_none_requires_specific_reason(self):
        for row in ('none | ', 'none |   '):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, 'plan library admission malformed'):
                pilot.normalize(self.plan([row]), self.allowed)

    def test_admission_entry_bounds_and_preservation(self):
        # A syntactically valid long entry remains intact through neutralization.
        prefix, suffix = 'Need | json | ', ' | docs | a.py'
        entry = prefix + 'x' * (300 - len(prefix) - len(suffix)) + suffix
        self.assertEqual(len(pilot.validate_admission([entry])[0]), len(entry))
        with self.assertRaisesRegex(ValueError, 'plan library admission malformed'):
            pilot.validate_admission([entry + 'x'])

    def test_admission_inventory_bootstrap_and_json_authoritative(self):
        self.assertEqual(pilot.admitted_libraries()['jsonschema'], '4.10.3')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'sup'
            (root / 'engine').mkdir(parents=True)
            (root / 'ci').mkdir()
            path = root / 'ci' / 'admitted-libraries.json'
            path.write_text(json.dumps({'approved': '1.2'}))
            original = pilot.__file__
            try:
                pilot.__file__ = str(root / 'engine' / 'tooling_pilot.py')
                self.assertEqual(pilot.admitted_libraries(), {'approved': '1.2'})
            finally:
                pilot.__file__ = original

    def test_prompt_and_body_helpers_include_frozen_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp) / 'plan.json'
            plan.write_text(json.dumps(self.plan()))
            prompt = pilot.admission_action(['tooling_pilot.py', 'admission', 'prompt', str(plan)])
            self.assertEqual(prompt, 0)


if __name__ == '__main__':
    unittest.main()
