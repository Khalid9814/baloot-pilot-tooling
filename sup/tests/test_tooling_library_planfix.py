"""Regression tests for deterministic required-library plan rows."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PILOT = load('tooling_pilot_planfix', ROOT / 'sup/engine/tooling_pilot.py')
ADMISSION = load('tooling_admission_planfix', ROOT / 'sup/engine/tooling_admission.py')
GATE = load('library_gate_planfix', ROOT / 'sup/engine/library_gate.py')


def issue_table(rows):
    header = (
        '## Required libraries\n\n'
        '| need | library@version | exact API the writer must call | calling file |\n'
        '| --- | --- | --- | --- |\n')
    return header + '\n'.join('| ' + ' | '.join(row) + ' |' for row in rows)


ISSUE_ROWS = [
    ('configured SSH command parsing', 'shlex (stdlib)',
     'shlex.split, shlex.join', 'sup/claim_outcomes/__init__.py'),
    ('central state-root derivation', 'pathlib (stdlib)',
     'Path.resolve, Path.parents', 'sup/claim_outcomes/__init__.py'),
    ('remote process transport', 'subprocess (stdlib)',
     'subprocess.run(argv, input=payload_bytes, capture_output=True, timeout=90)',
     'sup/claim_outcomes/__init__.py'),
    ('payload and receipt schema validation', 'jsonschema@4.10.3',
     'Draft202012Validator.validate', 'sup/claim_outcomes/__init__.py'),
    ('payload and receipt decoding/encoding', 'json (stdlib)',
     ('json.loads(object_pairs_hook=_pairs), json.dumps(sort_keys=True, '
      'separators=(",", ":"), ensure_ascii=True)'), 'sup/claim_outcomes/__init__.py'),
    ('duplicate JSON key refusal', 'json (stdlib)',
     'json.loads(object_pairs_hook=_pairs) with the repository helper _pairs',
     'sup/claim_outcomes/__init__.py'),
    ('transport CLI parsing', 'argparse (stdlib)',
     'ArgumentParser.add_subparsers, add_argument, parse_args',
     'sup/claim_outcomes/__init__.py'),
    ('test child process execution', 'subprocess (stdlib)',
     'subprocess.run', 'sup/tests/test_p0_12_claim_transport.py'),
    ('test interpreter path', 'sys (stdlib)', 'sys.executable',
     'sup/tests/test_p0_12_claim_transport.py'),
    ('test cases', 'unittest (stdlib)', 'unittest.TestCase',
     'sup/tests/test_p0_12_claim_transport.py'),
    ('payload stdin bytes', 'sys (stdlib)', 'sys.stdin.buffer.read',
     'sup/claim_outcomes/__init__.py'),
    ('row and receipt digests', 'hashlib (stdlib)', 'hashlib.sha256',
     'sup/claim_outcomes/__init__.py'),
    ('fixed digest and pr grammars', 're (stdlib)',
     're.fullmatch for the pr and digest grammars', 'sup/claim_outcomes/__init__.py'),
]
ISSUE = (issue_table(ISSUE_ROWS)
         + '\n\n## Allowed files\n\n- `sup/engine/tooling_pilot.py`\n')
ALLOWED = ['sup/engine/tooling_pilot.py']
RECEIPT = 'CPython 3.12 Library Reference, checked 2026-11-27'


def base_plan(**overrides):
    plan = {
        'files': ALLOWED,
        'approach': 'reuse established helpers',
        'reuse': 'existing library gate',
        'tests': ['focused unit tests'],
    }
    plan.update(overrides)
    return plan


def receipt_rows():
    return [RECEIPT] * 13


def admission_row(index, provider, api=None):
    source = ISSUE_ROWS[index]
    return ' | '.join((source[0], provider, api or source[2], RECEIPT, source[3]))


class PlanfixTests(unittest.TestCase):
    def test_admission_wrapper_passes_repair_mode_to_python(self):
        source = (ROOT / 'sup/engine/tooling-pilot.sh').read_text(encoding='utf-8')
        start = source.index('admission() {')
        end = source.index('\n}', start)
        body = source[start:end]
        self.assertRegex(
            body,
            r'PILOT_REPAIR_PLAN=\$\{REPAIR_PR:\+1\}\s+python3 -I -B '
            r'"\$ENGINE/sup/engine/tooling_admission\.py"')

    def test_plan_normalizer_receives_repair_mode(self):
        source = (ROOT / 'sup/engine/tooling-pilot.sh').read_text(encoding='utf-8')
        start = source.index('PLAN_CHECK=$RUN/plan-check.txt')
        end = source.index('\nadmission required-plan', start)
        body = source[start:end]
        self.assertRegex(
            body,
            r'PILOT_REPAIR_PLAN=\$\{REPAIR_PR:\+1\}\s+python3 -I -B '
            r'"\$ENGINE/sup/engine/tooling_pilot\.py"')

    def test_plan_prompt_requests_receipts_not_rows(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            schema = ADMISSION.planner_schema()
        self.assertIn('library_admission_receipts', schema)
        self.assertIn('at most 80 characters', schema)
        self.assertIn('do not return library_admission rows', schema.lower())

    def test_repair_schema_carries_legacy_receipt_verbatim(self):
        receipt = (
            'Python 3.12 JSON documentation, retrieved 2026-11-20 with the prior '
            'long-form reference annotation'
        )
        row = 'Legacy JSON | json | json.loads | ' + receipt + ' | sup/engine/tooling_pilot.py'
        body = '## LIBRARY_ADMISSION\n```text\n' + row + '\n```\n'
        self.assertGreater(len(receipt), 80)
        with mock.patch.dict(os.environ, {
                'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1', 'PILOT_REPAIR_PLAN': '1'}):
            schema = ADMISSION.planner_schema()
        self.assertIn('"library_admission"', schema)
        self.assertNotIn('library_admission_receipts', schema)
        self.assertEqual(ADMISSION.validate_admission([row]), [row])
        ADMISSION.validate_repair_body(body, [row])

    def test_issue_503_paraphrases_cannot_change_derived_rows(self):
        rows = [
            admission_row(0, 'shlex'),
            admission_row(1, 'pathlib'),
            admission_row(2, 'subprocess'),
            admission_row(3, 'jsonschema@4.10.3'),
            admission_row(4, 'json', ISSUE_ROWS[4][2].replace(
                'separators=(",", ":")', "separators=(',', ':')")),
            admission_row(5, 'json', ISSUE_ROWS[5][2].replace(
                'the repository helper ', 'repository helper ')),
            admission_row(6, 'argparse'),
            admission_row(7, 'subprocess'),
            admission_row(8, 'sys'),
            admission_row(9, 'unittest'),
            admission_row(10, 'sys'),
            admission_row(11, 'hashlib'),
            admission_row(12, 're', ISSUE_ROWS[12][2].replace(
                'for the pr and digest', 'for pr and digest')),
        ]
        paraphrased = base_plan(
            library_admission=rows,
            library_admission_receipts=receipt_rows())
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            issue_path.write_text(ISSUE, encoding='utf-8')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                normalized = PILOT.normalize(paraphrased, ALLOWED, ISSUE)
                plan_path.write_text(json.dumps(normalized), encoding='utf-8')
                GATE.bind_plan(issue_path, plan_path)
        fields = [ADMISSION.split_admission_fields(row) for row in normalized['library_admission']]
        parsed = GATE._required_section(ISSUE)['rows']
        self.assertEqual(len(fields), 13)
        for actual, expected in zip(fields, parsed):
            self.assertEqual(actual[0], expected[0])
            self.assertEqual(actual[1], GATE._plan_provider(expected[1]))
            self.assertEqual(actual[2], expected[2])
            self.assertEqual(actual[4], expected[3])

    def test_table_api_fields_are_copied_exactly(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            result = GATE.derive_plan_rows(ISSUE, receipt_rows())
        parsed = GATE._required_section(ISSUE)['rows']
        for actual, expected in zip(result, parsed):
            fields = ADMISSION.split_admission_fields(actual)
            self.assertEqual(fields[2], expected[2])
            self.assertEqual(fields[4], expected[3])
        self.assertEqual(
            ADMISSION.split_admission_fields(result[4])[2],
            ('json.loads(object_pairs_hook=_pairs), json.dumps(sort_keys=True, '
             'separators=(",", ":"), ensure_ascii=True)'))
        self.assertEqual(
            ADMISSION.split_admission_fields(result[5])[2],
            'json.loads(object_pairs_hook=_pairs) with the repository helper _pairs')
        self.assertEqual(
            ADMISSION.split_admission_fields(result[12])[2],
            're.fullmatch for the pr and digest grammars')

    def test_receipt_count_and_receipt_grammar_are_enforced(self):
        long_receipt = 'x' * 60 + ', checked 2026-11-27'
        receipts = receipt_rows()
        receipts[4] = long_receipt
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            rows = GATE.derive_plan_rows(ISSUE, receipts)
            self.assertEqual(len(rows[4]), 269)
            self.assertEqual(len(ADMISSION.validate_admission(rows)), 13)
            escaped_pipe = list(receipt_rows())
            escaped_pipe[0] = r'Python\|3.12 docs, checked 2026-11-27'
            escaped_rows = GATE.derive_plan_rows(ISSUE, escaped_pipe)
            self.assertEqual(
                ADMISSION.split_admission_fields(escaped_rows[0])[3],
                r'Python\|3.12 docs, checked 2026-11-27')
            for invalid in (receipts[:-1], receipts + [RECEIPT],
                            [*receipt_rows()[:4], 'x' * 61 + ', checked 2026-11-27', *receipt_rows()[5:]],
                            [*receipt_rows()[:4], 'x, checked 2026-11-27 | other', *receipt_rows()[5:]],
                            [*receipt_rows()[:4], 'x, checked 2026-11-27\nother', *receipt_rows()[5:]],
                            [*receipt_rows()[:4], 'x`y, checked 2026-11-27', *receipt_rows()[5:]],
                            [*receipt_rows()[:4], 'x\x01y, checked 2026-11-27', *receipt_rows()[5:]],
                            [*receipt_rows()[:4], '', *receipt_rows()[5:]]):
                with self.subTest(receipt=invalid[4]):
                    with self.assertRaises(ValueError):
                        GATE.derive_plan_rows(ISSUE, invalid)

    def test_none_section_refuses_extra_receipts(self):
        none_issue = (
            '## Required libraries\n\n'
            'None: the change only wires existing in-repo helpers\n\n'
            'Existing helpers: repo:sup/engine/library_gate.py#bind_plan\n')
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            with self.assertRaisesRegex(ValueError, 'receipt count mismatch'):
                GATE.derive_plan_rows(none_issue, ['junk', 'more'])

    def test_none_and_exception_rows_are_derived_without_planner_rewording(self):
        none_issue = (
            '## Required libraries\n\n'
            'None: the change only wires existing in-repo helpers\n\n'
            'Existing helpers: repo:sup/engine/library_gate.py#bind_plan\n')
        exception_issue = issue_table([(
            'exception: parse fixed records', 'exception',
            'exception: handwritten parser; spec: SPEC-1 section 2',
            'sup/engine/tooling_pilot.py; edge-case tests: malformed records; '
            'bypass tests: duplicate keys')])
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            self.assertEqual(GATE.derive_plan_rows(none_issue, []),
                             ['none | no generic logic is added'])
            exception_rows = GATE.derive_plan_rows(exception_issue, [])
            self.assertEqual(exception_rows, [
                'exception | parse fixed records | exception: handwritten parser | SPEC-1 section 2 | '
                'edge-case tests:malformed records; bypass tests:duplicate keys'])

    def test_writer_none_admission_is_accepted_with_required_library_profile(self):
        none_issue = (
            '## Required libraries\n\n'
            'None: the change only wires existing in-repo helpers\n\n'
            'Existing helpers: repo:sup/engine/library_gate.py#bind_plan\n'
            '\n## LIBRARY_ADMISSION\n\n'
            '```text\nnone | no generic logic is added\n```\n')
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            rows = GATE.derive_plan_rows(none_issue, [])
        self.assertEqual(rows, ['none | no generic logic is added'])

    def test_bind_plan_still_refuses_changed_api_or_provider(self):
        good = GATE.derive_plan_rows(ISSUE, receipt_rows())
        for index, replacement in ((0, 'shlex.split, shlex.join; altered'),
                                   (0, 'pathlib')):
            changed = list(good)
            fields = ADMISSION.split_admission_fields(changed[index])
            if index == 0 and replacement == 'pathlib':
                fields[1] = replacement
            else:
                fields[2] = replacement
            changed[index] = ' | '.join(fields)
            with tempfile.TemporaryDirectory() as directory:
                issue_path = Path(directory) / 'issue.md'
                plan_path = Path(directory) / 'plan.json'
                issue_path.write_text(ISSUE, encoding='utf-8')
                plan_path.write_text(json.dumps({'library_admission': changed}), encoding='utf-8')
                with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                    with self.assertRaisesRegex(ValueError, 'does not match Required libraries'):
                        GATE.bind_plan(issue_path, plan_path)

    def test_bind_plan_still_accepts_planner_receipts(self):
        rows = [('configured command parsing', 'shlex (stdlib)',
                 'shlex.split', 'sup/engine/tooling_pilot.py')]
        issue_body = (issue_table(rows)
                      + '\n\n## LIBRARY_ADMISSION\n\n'
                      + '```text\nconfigured command parsing | shlex | shlex.split | '
                      + 'Writer docs, checked 2026-12-01 | sup/engine/tooling_pilot.py\n```\n')
        plan_row = (
            'configured command parsing | shlex | shlex.split | Planner docs, checked 2026-12-02 '
            '| sup/engine/tooling_pilot.py')
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            issue_path.write_text(issue_body, encoding='utf-8')
            plan_path.write_text(json.dumps({'library_admission': [plan_row]}), encoding='utf-8')
            for env in ({'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'},
                        {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1', 'PILOT_REPAIR_PLAN': '1'}):
                with mock.patch.dict(os.environ, env, clear=True):
                    result = GATE.bind_plan(issue_path, plan_path)
                self.assertEqual(result, 0)

    def test_plan_refusal_rewrites_dependency_request_message_exactly(self):
        source = (ROOT / 'sup/engine/tooling-pilot.sh').read_text(encoding='utf-8')
        self.assertIn("sed 's/^DEPENDENCY_REQUEST:/plan library gate: /'", source)
        result = subprocess.run(
            ['sed', 's/^DEPENDENCY_REQUEST:/plan library gate: /'],
            input='DEPENDENCY_REQUEST: malformed library admission\n',
            capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout, 'plan library gate:  malformed library admission\n')

    def test_rows_only_plan_keeps_existing_path_unchanged(self):
        rows = [admission_row(0, 'shlex')]
        value = base_plan(library_admission=rows)
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            normalized = PILOT.normalize(value, ALLOWED, ISSUE)
        self.assertEqual(normalized['library_admission'], rows)

    def test_receipts_key_is_ignored_outside_the_opt_in_profile(self):
        rows = ['Configured JSON | json | json.loads | ' + RECEIPT +
                ' | sup/engine/tooling_pilot.py']
        value = base_plan(library_admission=rows,
                          library_admission_receipts=receipt_rows())
        with mock.patch.dict(os.environ, {}, clear=True):
            normalized = PILOT.normalize(value, ALLOWED, ISSUE)
        self.assertEqual(normalized['library_admission'], rows)

    def test_receipts_without_issue_body_are_refused(self):
        value = base_plan(library_admission=['none | no generic logic is added'],
                          library_admission_receipts=[])
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            with self.assertRaisesRegex(ValueError, 'receipts need the issue body'):
                PILOT.normalize(value, ALLOWED, None)


if __name__ == '__main__':
    unittest.main()
