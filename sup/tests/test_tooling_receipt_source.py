"""Writer-supplied required-library receipt regressions."""
import importlib.util
import json
import os
import subprocess
import sys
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


GATE = load('receipt_gate', ROOT / 'sup/engine/library_gate.py')
PILOT = load('receipt_pilot', ROOT / 'sup/engine/tooling_pilot.py')
ADMISSION = load('receipt_admission', ROOT / 'sup/engine/tooling_admission.py')
NEED = ('parse configuration', 'json (stdlib)', 'json.loads', 'sup/engine/tooling_pilot.py')
RECEIPT = 'Python 3.12 json docs, checked 2026-12-01'
WRITER = 'parse configuration | json | json.loads | ' + RECEIPT + ' | ' + NEED[3]


def issue(row=NEED, writer=WRITER, fence=True):
    table = ('## Required libraries\n\n| need | library@version | exact API the writer must call | calling file |\n'
             '| --- | --- | --- | --- |\n| ' + ' | '.join(row) + ' |\n')
    section = '\n## LIBRARY_ADMISSION\n\n'
    if fence:
        section += '```text\n' + writer + '\n```\n'
    else:
        section += writer + '\n'
    return table + section


def helper_issue(writer='none | no generic logic is added'):
    body = ('## Required libraries\n\n'
            'None: the change only wires existing in-repo helpers\n\n'
            'Existing helpers: repo:sup/engine/tooling_pilot.py#allowed_paths\n'
            '\n## LIBRARY_ADMISSION\n\n```text\n' + writer + '\n```\n')
    return body


def plan(**overrides):
    result = {'files': ['sup/engine/tooling_pilot.py'], 'approach': 'reuse helpers',
              'reuse': 'existing gate', 'tests': ['focused test']}
    result.update(overrides)
    return result


class ReceiptSourceTests(unittest.TestCase):
    def raises(self, message, body, receipts=None):
        with self.assertRaises(ValueError) as caught:
            GATE.derive_plan_rows(body, receipts)
        self.assertEqual(str(caught.exception), message)

    def test_writer_receipt_wins_over_planner(self):
        row = GATE.derive_plan_rows(issue(), [])[0]
        self.assertIn(RECEIPT, row)

    def test_absent_section_uses_planner_receipts(self):
        body = issue().split('\n## LIBRARY_ADMISSION')[0]
        self.assertIn(RECEIPT, GATE.derive_plan_rows(body, [RECEIPT])[0])

    def test_writer_row_must_match_each_table_field(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            self.assertIn(RECEIPT, GATE.derive_plan_rows(issue(), [])[0])
        for index, replacement in enumerate((
                'different need', 'pathlib (stdlib)', 'Path.read_text', 'other.py')):
            changed = list(NEED)
            changed[index] = replacement
            with self.subTest(field=index):
                body = issue(row=tuple(changed))
                self.raises('DEPENDENCY_REQUEST: writer library admission does not match Required libraries',
                            body, [RECEIPT])

    def test_extra_writer_row_refused(self):
        body = issue(writer=WRITER + '\nextra | json | json.loads | ' + RECEIPT + ' | ' + NEED[3])
        self.raises('DEPENDENCY_REQUEST: writer library admission does not match Required libraries',
                    body, [RECEIPT])

    def test_missing_writer_row_refused(self):
        self.raises('DEPENDENCY_REQUEST: writer library admission does not match Required libraries',
                    issue(writer=''), [RECEIPT])

    def test_duplicate_writer_row_refused(self):
        self.raises('DEPENDENCY_REQUEST: malformed writer library admission',
                    issue(writer=WRITER + '\n' + WRITER), [RECEIPT])

    def test_writer_receipt_shape_refused(self):
        for receipt in ('x' * 81, 'no date', '`bad`, checked 2026-12-01'):
            row = WRITER.replace(RECEIPT, receipt)
            with self.subTest(receipt=receipt):
                self.raises('DEPENDENCY_REQUEST: malformed library admission receipt',
                            issue(writer=row), ['unused'])

    def test_repo_receipt_must_name_provider(self):
        row = ('repo helper', 'repo:sup/engine/tooling_admission.py#_admission_headings',
               '_admission_headings(tokens)', 'sup/engine/library_gate.py')
        valid = 'tooling_admission.py#_admission_headings, checked 2026-12-01'
        body = issue(row=row, writer='repo helper | repo:sup/engine/tooling_admission.py#_admission_headings | '
                     '_admission_headings(tokens) | ' + valid + ' | sup/engine/library_gate.py')
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            self.assertEqual(len(GATE.derive_plan_rows(body, [RECEIPT])), 1)
        for receipt in ('wrong.py#_admission_headings, checked 2026-12-01',
                        'tooling_admission.py#wrong, checked 2026-12-01'):
            bad = body.replace(valid, receipt)
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                self.raises('DEPENDENCY_REQUEST: writer library receipt does not name the repo provider',
                            bad, [RECEIPT])

    def test_writer_section_fence_and_plain_forms(self):
        for fenced in (True, False):
            with self.subTest(fenced=fenced):
                self.assertEqual(GATE.writer_receipts(issue(fence=fenced))[('parse configuration', 'json',
                                 'json.loads', NEED[3])], RECEIPT)

    def test_malformed_writer_section_refused(self):
        short = issue(writer='parse configuration | json | json.loads | ' + NEED[3])
        duplicate = issue() + '\n## LIBRARY_ADMISSION\n\n' + WRITER
        for body in (short, duplicate, issue(writer='not a row')):
            with self.subTest(body=body):
                self.raises('DEPENDENCY_REQUEST: malformed writer library admission', body, [RECEIPT])

    def test_exception_rows_are_ignored(self):
        body = issue(writer=WRITER + '\nexception | x | y | z | w')
        self.assertIn(RECEIPT, GATE.derive_plan_rows(body, [RECEIPT])[0])

    def test_two_field_none_row_is_accepted_for_helper_only_issue(self):
        self.assertEqual(
            GATE.derive_plan_rows(helper_issue(), []),
            ['none | no generic logic is added'])

    def test_two_field_none_row_cannot_mix_with_other_writer_rows(self):
        none_row = 'none | no generic logic is added'
        for writer in (none_row + '\n' + WRITER, WRITER + '\n' + none_row,
                       none_row + '\nexception | x | y | z | w',
                       'exception | x | y | z | w\n' + none_row):
            with self.subTest(writer=writer):
                self.raises(
                    'DEPENDENCY_REQUEST: malformed writer library admission',
                    helper_issue(writer), [])

    def test_frozen_plan_gate_refuses_ordinary_writer_row_for_none_issue(self):
        issue_body = helper_issue(WRITER)
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            issue_path.write_text(issue_body, encoding='utf-8')
            plan_path.write_text(json.dumps({
                'library_admission': ['none | no generic logic is added']}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                with self.assertRaises(ValueError) as caught:
                    GATE.bind_plan(issue_path, plan_path)
        self.assertEqual(
            str(caught.exception),
            'DEPENDENCY_REQUEST: library admission does not match Required libraries')

    def test_frozen_plan_gate_accepts_exact_none_row(self):
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            issue_path.write_text(helper_issue(), encoding='utf-8')
            plan_path.write_text(json.dumps({
                'library_admission': ['none | no generic logic is added']}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                result = GATE.bind_plan(issue_path, plan_path)
        self.assertEqual(result, 0)

    def test_malformed_none_variants_are_refused(self):
        for row in ('none', 'none | other', 'none | no generic logic is added | extra',
                    'none | x | y | z | w',
                    'none | no generic logic is added\nnone | no generic logic is added'):
            with self.subTest(row=row):
                self.raises(
                    'DEPENDENCY_REQUEST: malformed writer library admission',
                    helper_issue(row), [])

    def test_normalize_uses_writer_section_without_planner_receipts(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            result = PILOT.normalize(plan(), ['sup/engine/tooling_pilot.py'], issue())
        self.assertIn(RECEIPT, result['library_admission'][0])

    def test_normalize_repair_rows_stay_verbatim(self):
        long_receipt = 'legacy reference ' + ('x' * 80)
        row = 'parse configuration | json | json.loads | ' + long_receipt + ' | ' + NEED[3]
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1',
                                          'PILOT_REPAIR_PLAN': '1'}):
            result = PILOT.normalize(plan(library_admission=[row]), ['sup/engine/tooling_pilot.py'], issue())
        self.assertEqual(result['library_admission'], [row])

    def test_fresh_plan_rows_cannot_replace_writer_receipts(self):
        substituted = ['parse configuration | json | json.loads | Planner source, checked 2026-12-01 | '
                       + NEED[3]]
        for receipts in (None, ['Planner source, checked 2026-12-01']):
            with self.subTest(receipts=receipts):
                value = plan(library_admission=substituted)
                if receipts is not None:
                    value['library_admission_receipts'] = receipts
                with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                    result = PILOT.normalize(
                        value, ['sup/engine/tooling_pilot.py'], issue())
                self.assertEqual(result['library_admission'], [
                    'parse configuration | json | json.loads | ' + RECEIPT + ' | ' + NEED[3]])

    def test_fresh_admission_rows_without_receipts_use_writer_authority(self):
        substituted = ('parse configuration | json | json.loads | '
                       'Planner source, checked 2026-12-01 | ' + NEED[3])
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            result = PILOT.normalize(
                plan(library_admission=[substituted]),
                ['sup/engine/tooling_pilot.py'], issue())
        self.assertEqual(result['library_admission'], [WRITER])

    def test_fresh_plan_receipts_without_writer_section_are_used(self):
        body = issue().split('\n## LIBRARY_ADMISSION')[0]
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            result = PILOT.normalize(
                plan(library_admission_receipts=[RECEIPT]),
                ['sup/engine/tooling_pilot.py'], body)
        self.assertEqual(result['library_admission'], [
            'parse configuration | json | json.loads | ' + RECEIPT + ' | ' + NEED[3]])

    def test_fresh_plan_without_receipts_or_writer_section_is_refused(self):
        body = issue().split('\n## LIBRARY_ADMISSION')[0]
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            with self.assertRaises(ValueError) as caught:
                PILOT.normalize(
                    plan(library_admission=[WRITER]), ['sup/engine/tooling_pilot.py'], body)
        self.assertEqual(
            str(caught.exception),
            'DEPENDENCY_REQUEST: library admission receipt count mismatch')

    def test_fresh_admission_rows_without_issue_body_are_refused(self):
        with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
            with self.assertRaises(ValueError) as caught:
                PILOT.normalize(
                    plan(library_admission=[WRITER]), ['sup/engine/tooling_pilot.py'])
        self.assertEqual(
            str(caught.exception),
            'plan library admission receipts need the issue body')

    def test_bind_plan_still_accepts_planner_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            issue_path.write_text(issue(), encoding='utf-8')
            plan_path.write_text(json.dumps({'library_admission': [
                'parse configuration | json | json.loads | Other source, checked 2026-12-01 | '
                + NEED[3]]}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                with self.assertRaises(ValueError) as caught:
                    GATE.bind_plan(issue_path, plan_path)
            self.assertEqual(
                str(caught.exception),
                'DEPENDENCY_REQUEST: library admission does not match Required libraries')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1',
                                              'PILOT_REPAIR_PLAN': '1'}):
                self.assertEqual(GATE.bind_plan(issue_path, plan_path), 0)

    def test_cli_plan_takes_writer_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            issue_path = Path(directory) / 'issue.md'
            plan_path = Path(directory) / 'plan.json'
            output_path = Path(directory) / 'output.json'
            issue_path.write_text(issue() + '\n## Allowed files\n\n- `sup/engine/tooling_pilot.py`\n', encoding='utf-8')
            plan_path.write_text(json.dumps(plan(library_admission_receipts=['x' * 90])), encoding='utf-8')
            env = dict(os.environ)
            env.pop('PYTHONPATH', None)
            env['PILOT_REQUIRE_REQUIRED_LIBRARIES'] = '1'
            result = subprocess.run([sys.executable, '-B', str(ROOT / 'sup/engine/tooling_pilot.py'),
                                     str(issue_path), str(plan_path), str(output_path)],
                                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(RECEIPT, json.loads(output_path.read_text(encoding='utf-8'))['library_admission'][0])


if __name__ == '__main__':
    unittest.main()
