"""Tests for the issue queue spec preflight."""
import json
import os
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from sup.engine import spec_preflight


class SpecPreflightTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'pilot@example.invalid')
        self.git('config', 'user.name', 'Pilot Test')
        (self.root / 'sup/tests').mkdir(parents=True)
        (self.root / 'sup/tests/test_existing.py').write_text(
            'class Existing(unittest.TestCase):\n'
            '    def test_present(self):\n'
            '        self.assertTrue(True)\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.ref = self.git('rev-parse', 'HEAD').strip()
        self.initial_ref = self.ref
        self.spec_path = self.root / 'issue.md'
        self.write_spec(self.valid_spec())

    def tearDown(self):
        self.temporary.cleanup()

    def git(self, *args):
        result = subprocess.run(['git', *args], cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=True, text=True)
        return result.stdout

    def valid_spec(self):
        return ('## Required libraries\n\n'
                'None: the change only wires existing in-repo helpers\n\n'
                'Existing helpers: repo:sup/engine/library_gate.py#derive_plan_rows\n\n'
                '## LIBRARY_ADMISSION\n\n'
                '```text\nnone | no generic logic is added\n```\n\n'
                '## Named test\n\n'
                '| Named test | Test file |\n|---|---|\n'
                '| existing: Existing.test_present | sup/tests/test_existing.py |\n\n'
                '## File budgets\n\n'
                '| file | current lines | added lines |\n|---|---|---|\n'
                '| `sup/tests/test_existing.py` | 3 | 0 |\n\n'
                '## Allowed files\n\n- `sup/tests/test_existing.py`\n')

    def run_check(self):
        return spec_preflight.check(self.spec_path, self.root, self.ref)

    def write_spec(self, value):
        self.spec_path.write_text(value, encoding='utf-8')

    def check_text(self, value):
        self.write_spec(value)
        return self.run_check()

    def assert_value_error(self, expected, function, *args):
        try:
            function(*args)
        except ValueError as error:
            self.assertEqual(expected, str(error))
        else:
            self.fail('expected ValueError')

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD').strip()

    def add_seal(self, name, record='sup/checks/sample-extraction.json'):
        path = self.root / record
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"files": [' + json.dumps(name) + ']}',
                        encoding='utf-8')
        self.ref = self.commit('add seal')

    def reset_fixture(self):
        self.git('reset', '--hard', self.initial_ref)
        self.git('clean', '-fd')
        self.ref = self.initial_ref
        self.write_spec(self.valid_spec())

    def with_allowed(self, text, name='sup/tests/test_existing.py'):
        return text.replace('sup/tests/test_existing.py', name)

    def with_budget(self, text, name, current, added):
        text = text.replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            f'| `{name}` | {current} | {added} |')
        return text.replace('- `sup/tests/test_existing.py`', f'- `{name}`')

    def budget_spec(self, rows):
        text = self.valid_spec().replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            '\n'.join(f'| `{name}` | {current} | {added} |'
                      for name, current, added in rows))
        allowed = '\n'.join(f'- `{name}`' for name, _, _ in rows)
        return text.replace('- `sup/tests/test_existing.py`', allowed)

    def test_valid_spec_passes(self):
        self.assertEqual([], self.run_check())

    def test_spec_must_be_regular_file(self):
        self.spec_path.unlink()
        self.spec_path.mkdir()
        self.assertEqual(['spec file is not a regular file'], self.run_check())

    def test_spec_size_cap(self):
        self.spec_path.write_bytes(b'x' * 65537)
        self.assertEqual(['spec file exceeds 65536 bytes'], self.run_check())

    def test_spec_must_be_utf8(self):
        self.spec_path.write_bytes(b'\xff')
        self.assertEqual(['spec file is not UTF-8'], self.run_check())

    def test_bad_ref_single_message(self):
        self.assertEqual(['DEPENDENCY_REQUEST: frozen import gate Git error'],
                         spec_preflight.check(self.spec_path, self.root, 'missing-ref'))

    def test_allowed_errors_pass_through(self):
        self.spec_path.write_text('## Allowed files\n\nno bullets\n', encoding='utf-8')
        self.assertEqual(['allowed-files section not parseable'], self.run_check())

    def test_allowed_section_duplicate_variant_and_blank_rows(self):
        text = self.valid_spec().replace(
            '- `sup/tests/test_existing.py`', '- `sup/tests/test_existing.py`\n\n')
        self.assertEqual([], self.check_text(text))
        cases = [
            ('duplicate', text.replace('## Allowed files', '## Allowed files\n\n'
                                        '## Allowed files', 1),
             ['allowed-files section not parseable']),
            ('heading variant', text.replace('## Allowed files', '## allowed files'),
             ['allowed-files section missing']),
            ('fenced item', text.replace('- `sup/tests/test_existing.py`',
                                         '```text\n- `sup/tests/test_existing.py`\n```'),
             ['allowed-files section not parseable']),
        ]
        for name, value, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(value))

    def test_library_section_missing_or_duplicated(self):
        self.spec_path.write_text(self.valid_spec().replace('## LIBRARY_ADMISSION',
                                                            '## Library info'), encoding='utf-8')
        self.assertEqual(['LIBRARY_ADMISSION section missing or duplicated'], self.run_check())

    def test_library_section_duplicate_variant_and_blank_row(self):
        text = self.valid_spec() + '\n## LIBRARY_ADMISSION\n\n```text\nnone | no generic logic is added\n```\n'
        self.assertEqual(
            ['LIBRARY_ADMISSION section missing or duplicated'], self.check_text(text))
        variant = self.valid_spec().replace('## LIBRARY_ADMISSION', '## library_admission')
        self.assertEqual(
            ['LIBRARY_ADMISSION section missing or duplicated'], self.check_text(variant))
        blank = self.valid_spec().replace(
            '```text\nnone | no generic logic is added', '```text\n\nnone | no generic logic is added')
        self.assert_value_error(
            'library admission rows differ from Required libraries',
            spec_preflight._libraries, blank)

    def test_library_fence_forms(self):
        text = self.valid_spec().replace(
            '```text\nnone | no generic logic is added\n```',
            '```text\nnone | no generic logic is added\n```')
        self.assertEqual([], self.check_text(text))
        unfenced = text.replace('```text\n', '').replace('\n```', '')
        self.assertEqual(
            ['library admission rows differ from Required libraries'],
            self.check_text(unfenced))
        unclosed = text.replace('\n```\n\n## Named test', '\n\n## Named test')
        self.assert_value_error(
            'DEPENDENCY_REQUEST: malformed Required libraries',
            spec_preflight._libraries, unclosed)

    def test_library_fenced_multi_row_receipts(self):
        text = self.valid_spec().replace(
            'none | no generic logic is added',
            'alpha | repo:sup/engine/library_gate.py#derive_plan_rows | api_a | '
            'source-a, checked 2026-12-02 | sup/engine/spec_preflight.py\n'
            'beta | repo:sup/engine/tooling_pilot.py#allowed_paths | api_b | '
            'source-b, checked 2026-12-02 | sup/engine/spec_preflight.py')
        rows = [
            'alpha | repo:sup/engine/library_gate.py#derive_plan_rows | api_a | '
            'source-a, checked 2026-12-02 | sup/engine/spec_preflight.py',
            'beta | repo:sup/engine/tooling_pilot.py#allowed_paths | api_b | '
            'source-b, checked 2026-12-02 | sup/engine/spec_preflight.py',
        ]
        with patch.object(spec_preflight.library_gate, 'derive_plan_rows',
                          return_value=rows) as derive:
            self.assertEqual([], self.check_text(text))
        derive.assert_called_once_with(text, [
            'source-a, checked 2026-12-02', 'source-b, checked 2026-12-02'])

    def test_library_rows_must_equal_table(self):
        text = self.valid_spec().replace(
            'none | no generic logic is added', 'none | unrelated row')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['library admission rows differ from Required libraries'], self.run_check())

    def test_named_table_required_and_errors(self):
        text = self.valid_spec().replace('| Named test | Test file |',
                                         '| Named killing test | Test file |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['named test table missing'], self.run_check())

    def test_existing_named_tests_must_exist(self):
        text = self.valid_spec().replace('Existing.test_present', 'Existing.test_absent')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['existing named test not found: Existing.test_absent'], self.run_check())

    def test_budget_table_shape(self):
        text = self.valid_spec().replace('| current lines | added lines |',
                                         '| lines now | added lines |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['file budgets table missing'], self.run_check())

    def test_budget_current_lines_measured(self):
        text = self.valid_spec().replace('| 3 | 0 |', '| 2 | 0 |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['budget current lines differ: sup/tests/test_existing.py declared 2 actual 3'],
                         self.run_check())

    def test_budget_file_cap(self):
        text = self.valid_spec().replace('| 3 | 0 |', '| 3 | 597 |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual([], self.run_check())
        text = text.replace('| 3 | 597 |', '| 3 | 598 |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['budget exceeds 600 lines: sup/tests/test_existing.py 601'],
                         self.run_check())

    def test_budget_test_added_cap(self):
        text = self.budget_spec([
            ('sup/tests/test_existing.py', 3, 500),
            ('sup/tests/test_extra.py', 0, 301)])
        self.assertEqual(['budget test added lines exceed 800: 801'],
                         self.check_text(text))

    def test_sections_stop_at_next_h2_and_require_one_table(self):
        cases = [
            ('wrong heading', self.valid_spec().replace('## File budgets', '## Budgets'),
             ['file-budgets section missing or duplicated']),
            ('heading variant', self.valid_spec().replace(
                '## File budgets', '## file budgets'),
             ['file-budgets section missing or duplicated']),
            ('duplicate heading', self.valid_spec().replace(
                '## Allowed files', '## File budgets\n\n## Allowed files'),
             ['file-budgets section missing or duplicated']),
            ('two tables', self.valid_spec().replace(
                '## Allowed files', '| extra | table |\n|---|---|\n| x | y |\n\n## Allowed files'),
             ['file-budgets table missing']),
            ('later heading excluded', self.valid_spec().replace(
                '## Allowed files', '## Notes\n\n| file | current lines | added lines |\n'
                '|---|---|---|\n| `docs/later.md` | 0 | 0 |\n\n## Allowed files'),
             []),
        ]
        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(text))
        later = cases[-1][1]
        rows = spec_preflight._section_rows(spec_preflight._tokens(later), 'File budgets')
        self.assertEqual(1, sum(token.type == 'table_open' for token in rows))

    def test_library_row_shapes_and_exception_provider(self):
        prefix = '## LIBRARY_ADMISSION\n\n'
        exception = self.valid_spec().replace(
            'none | no generic logic is added', 'exception | a | b | c | d')
        with patch.object(spec_preflight.library_gate, 'derive_plan_rows',
                          return_value=['exception | a | b | c | d']) as derive:
            self.assertEqual([], self.check_text(exception))
            derive.assert_called_with(exception, [])
        cases = [
            ('four fields', self.valid_spec().replace(
                'none | no generic logic is added', 'provider | a | b | c'),
             ['DEPENDENCY_REQUEST: malformed Required libraries']),
            ('six fields', self.valid_spec().replace(
                'none | no generic logic is added', 'provider | a | b | c | d | e'),
             ['DEPENDENCY_REQUEST: malformed Required libraries']),
            ('need row', self.valid_spec().replace(
                'none | no generic logic is added', 'need | a'),
             ['DEPENDENCY_REQUEST: malformed Required libraries']),
        ]
        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(text))

    def test_library_receipt_path_and_required_flag(self):
        text = self.valid_spec().replace(
            'None: the change only wires existing in-repo helpers',
            '| need | library@version | exact API the writer must call | calling file |\n'
            '|---|---|---|---|\n'
            '| helper | repo:sup/engine/library_gate.py#derive_plan_rows | '
            'derive_plan_rows | sup/engine/spec_preflight.py |')
        text = text.replace('none | no generic logic is added',
                            'helper | repo:sup/engine/library_gate.py#derive_plan_rows | '
                            'derive_plan_rows | source, checked 2026-12-02 | '
                            'sup/engine/spec_preflight.py')
        self.assertEqual([], self.check_text(text))
        with patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '0'}):
            self.assertEqual([], self.run_check())
        refused = text.replace('source, checked 2026-12-02', 'bad receipt')
        self.assertEqual(
            ['DEPENDENCY_REQUEST: malformed library admission receipt'],
            self.check_text(refused))

    def test_named_test_syntax_error_and_new_test(self):
        bad = self.root / 'sup/tests/test_existing.py'
        bad.write_text('def (:\n', encoding='utf-8')
        self.ref = self.commit('add invalid test')
        self.assertEqual(
            ['named test syntax error sup/tests/test_existing.py: invalid syntax '
             '(test_existing.py, line 1)'],
            self.run_check())
        self.reset_fixture()
        text = self.valid_spec().replace(
            'existing: Existing.test_present', 'Existing.test_new')
        self.assertEqual([], self.check_text(text))

    def test_named_test_uses_candidate_ref(self):
        old_ref = self.ref
        (self.root / 'sup/tests/test_existing.py').unlink()
        self.commit('remove named test')
        self.assertEqual([], spec_preflight.check(self.spec_path, self.root, old_ref))

    def test_budget_header_and_integer_validation(self):
        cases = [
            ('case-folded header', self.valid_spec().replace(
                '| file | current lines | added lines |',
                '| File | Current Lines | Added Lines |'), []),
            ('bad current', self.valid_spec().replace('| 3 | 0 |', '| x | 0 |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | x | 0"]),
            ('bad added', self.valid_spec().replace('| 3 | 0 |', '| 3 | y |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | 3 | y"]),
            ('negative added', self.valid_spec().replace('| 3 | 0 |', '| 3 | -1 |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | 3 | -1"]),
            ('empty name', self.valid_spec().replace(
                '| `sup/tests/test_existing.py` | 3 | 0 |', '| `` | 3 | 0 |'),
             ["file budgets row malformed: '' | 3 | 0"]),
            ('duplicate name', self.valid_spec().replace(
                '| `sup/tests/test_existing.py` | 3 | 0 |',
                '| `sup/tests/test_existing.py` | 3 | 0 |\n'
                '| `sup/tests/test_existing.py` | 3 | 0 |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | 3 | 0"]),
            ('missing budget', self.valid_spec().replace(
                '- `sup/tests/test_existing.py`',
                '- `sup/tests/test_existing.py`\n- `sup/tests/extra.py`'),
             ['allowed file missing from budget: sup/tests/extra.py']),
            ('short row', self.valid_spec().replace(
                '| `sup/tests/test_existing.py` | 3 | 0 |',
                '| `sup/tests/test_existing.py` | 3 |'),
             ['file-budgets row malformed']),
            ('long row', self.valid_spec().replace(
                '| `sup/tests/test_existing.py` | 3 | 0 |',
                '| `sup/tests/test_existing.py` | 3 | 0 | extra |'),
             ['file-budgets row malformed']),
        ]
        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(text))

    def test_budget_parser_rejects_short_and_extra_rows(self):
        header = ['file', 'current lines', 'added lines']
        rows = [
            (['`sup/tests/test_existing.py`', '3'],
             'file budgets row malformed: `sup/tests/test_existing.py` | 3'),
            (['`sup/tests/test_existing.py`', '3', '0', 'extra'],
             'file budgets row malformed: `sup/tests/test_existing.py` | 3 | 0 | extra'),
        ]
        tokens = spec_preflight._tokens(self.valid_spec())
        for row, expected in rows:
            with self.subTest(row=row):
                with patch.object(spec_preflight, '_table_data',
                                  return_value=[header, row]):
                    self.assert_value_error(
                        expected, spec_preflight._budgets, tokens,
                        ['sup/tests/test_existing.py'], self.root, self.ref)

    def test_budget_caps_aggregate_and_classify_files(self):
        cases = [
            ('production 400', self.with_budget(self.valid_spec(),
             'sup/engine/new.py', 0, 400).replace(
                 '- `sup/tests/test_existing.py`', '- `sup/engine/new.py`'), []),
            ('production 401', self.with_budget(self.valid_spec(),
             'sup/engine/new.py', 0, 401).replace(
                 '- `sup/tests/test_existing.py`', '- `sup/engine/new.py`'),
             ['budget production added lines exceed 400: 401']),
            ('tests 800', self.budget_spec([
                ('sup/tests/test_existing.py', 3, 500),
                ('sup/tests/test_extra.py', 0, 300)]), []),
            ('total 1499', self.budget_spec([
                ('sup/tests/test_existing.py', 3, 500),
                ('sup/tests/test_extra.py', 0, 300),
                ('sup/engine/new.py', 0, 400), ('docs/new.md', 0, 299)]), []),
            ('total 1500', self.budget_spec([
                ('sup/tests/test_existing.py', 3, 500),
                ('sup/tests/test_extra.py', 0, 300),
                ('sup/engine/new.py', 0, 400), ('docs/new.md', 0, 300)]),
             ['budget total added lines reach 1500: 1500']),
            ('total 1501', self.budget_spec([
                ('sup/tests/test_existing.py', 3, 500),
                ('sup/tests/test_extra.py', 0, 300),
                ('sup/engine/new.py', 0, 400), ('docs/new.md', 0, 301)]),
             ['budget total added lines reach 1500: 1501']),
            ('shell production', self.with_budget(self.valid_spec(),
             'sup/new.sh', 0, 401).replace(
                 '- `sup/tests/test_existing.py`', '- `sup/new.sh`'),
             ['budget production added lines exceed 400: 401']),
        ]
        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(text))

    def test_sealed_record_selection_and_quoted_membership(self):
        names = [
            'a/extraction.json', 'sample-extraction.json', 'sup/prep/closure.json',
            'sup/baloot/closure.json', 'sup/checks/sample.json',
        ]
        for record in names:
            with self.subTest(record=record):
                self.reset_fixture()
                self.add_seal('sup/tests/test_existing.py', record)
                self.assertEqual(
                    ['sealed file not declared: sup/tests/test_existing.py'], self.run_check())
        for record in ('sup/checks/foo.txt', 'sup/x/foo.json'):
            with self.subTest(record=record):
                self.reset_fixture()
                self.add_seal('sup/tests/test_existing.py', record)
                self.assertEqual([], self.run_check())
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py')
        path = self.root / 'sup/checks/sample-extraction.json'
        path.write_text('sup/tests/test_existing.py', encoding='utf-8')
        self.ref = self.commit('make seal unquoted')
        self.assertEqual([], self.run_check())

    def test_sealed_frozen_owner_and_declaration_contract(self):
        self.add_seal('sup/tests/test_existing.py', 'sup/tests/runtime-entry-inventory.json')
        self.assertEqual([], self.run_check())
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py', 'sup/checks/other-text-debt.json')
        self.assertEqual(['frozen file in allowed files: sup/tests/test_existing.py'],
                         self.run_check())
        cases = [
            ('duplicate', '## Sealed files\n\n- `sup/tests/test_existing.py`\n'
             '## Sealed files\n\n- `sup/tests/test_existing.py`',
             ['sealed-files section not parseable']),
            ('heading variant', '## sealed files\n\n- `sup/tests/test_existing.py`',
             ['sealed file not declared: sup/tests/test_existing.py']),
            ('prose', '## Sealed files\n\nplain prose\n',
             ['sealed-files section not parseable']),
            ('empty', '## Sealed files\n\n',
             ['sealed-files section not parseable']),
            ('not allowed', '## Sealed files\n\n- `sup/tests/other.py`\n',
             ['declared sealed file not allowed: sup/tests/other.py']),
            ('not pinned', '## Sealed files\n\n- `sup/tests/test_existing.py`\n',
             ['declared sealed file is not pinned: sup/tests/test_existing.py']),
            ('inline only', '## Sealed files\n\n`sup/tests/test_existing.py`\n',
             []),
            ('section end', '## Sealed files\n\n## Notes\n\n'
             '- `sup/tests/test_existing.py`\n',
             ['sealed-files section not parseable']),
        ]
        for name, section, expected in cases:
            with self.subTest(name=name):
                self.reset_fixture()
                text = self.valid_spec().replace('## Allowed files',
                                                 section + '\n## Allowed files', 1)
                if name not in {'not allowed', 'not pinned', 'section end'}:
                    self.add_seal('sup/tests/test_existing.py')
                self.assertEqual(expected, self.check_text(text))
        pinned = self.valid_spec().replace('## Allowed files',
            '## Sealed files\n\n- `sup/tests/test_existing.py`\n\n## Allowed files')
        self.reset_fixture()
        self.add_seal('sup/tests/test_existing.py')
        self.assertEqual([], self.check_text(pinned))

    def test_section_text_heading_specific_error(self):
        tokens = spec_preflight._tokens(self.valid_spec())
        self.assert_value_error(
            'notes section missing', spec_preflight._section_text, tokens, 'Notes')

    def test_check_boundary_order_and_stage_behavior(self):
        self.spec_path.write_bytes(b'x' * 65536)
        self.assertEqual(['allowed-files section missing'], self.run_check())
        self.spec_path.write_bytes(b'x' * 65537)
        self.assertEqual(['spec file exceeds 65536 bytes'], self.run_check())
        self.write_spec(self.valid_spec())
        self.write_spec('not an allowed-files section')
        self.assertEqual(['DEPENDENCY_REQUEST: frozen import gate Git error'],
                         spec_preflight.check(self.spec_path, self.root, 'bad-ref'))
        with patch.object(Path, 'read_bytes', side_effect=OSError('gone')):
            self.assertEqual(['spec file is not a regular file'], self.run_check())
        cases = [
            ('one failure', self.valid_spec().replace('## LIBRARY_ADMISSION', '## Bad'),
             ['LIBRARY_ADMISSION section missing or duplicated']),
            ('library before named', self.valid_spec().replace('## LIBRARY_ADMISSION', '## Bad')
             .replace('| Named test | Test file |', '| Named wrong | Test file |'),
             ['LIBRARY_ADMISSION section missing or duplicated']),
            ('budget before sealed', self.valid_spec().replace('| current lines |', '| lines |'),
             ['file budgets table missing']),
        ]
        for name, value, expected in cases:
            with self.subTest(name=name):
                if name == 'budget before sealed':
                    self.add_seal('sup/tests/test_existing.py')
                self.assertEqual(expected, self.check_text(value))

    def test_main_arguments_and_refusal_format(self):
        with patch.object(spec_preflight, 'check', return_value=[]) as check:
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, spec_preflight.main([str(self.spec_path)]))
            self.assertEqual('spec check: ok\n', output.getvalue())
            check.assert_called_with(str(self.spec_path), '.', 'HEAD')
            with redirect_stdout(StringIO()):
                self.assertEqual(0, spec_preflight.main([str(self.spec_path), str(self.root)]))
            check.assert_called_with(str(self.spec_path), str(self.root), 'HEAD')
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(2, spec_preflight.main(['a', 'b', 'c', 'd']))
            self.assertEqual('spec check: usage: spec_preflight.py SPEC [ROOT [REF]]\n',
                             output.getvalue())
        with patch.object(spec_preflight, 'check', return_value=['bad spec']):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(1, spec_preflight.main(
                    [str(self.spec_path), str(self.root), self.ref]))
            self.assertEqual('spec check: bad spec\n', output.getvalue())
        with patch.object(spec_preflight, 'check', side_effect=IndexError('malformed')):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(1, spec_preflight.main([str(self.spec_path)]))
            self.assertEqual('spec check: internal error: IndexError\n', output.getvalue())

    def test_budget_files_equal_allowed(self):
        text = self.valid_spec().replace('| `sup/tests/test_existing.py` | 3 | 0 |',
                                         '| `sup/tests/extra.py` | 0 | 0 |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['budget file not in allowed files: sup/tests/extra.py'], self.run_check())

    def test_sealed_requires_declaration(self):
        (self.root / 'sup/checks').mkdir(parents=True)
        (self.root / 'sup/checks/sample-extraction.json').write_text(
            '{"files": ["sup/tests/test_existing.py"]}', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'seal fixture')
        self.ref = self.git('rev-parse', 'HEAD').strip()
        self.assertEqual(['sealed file not declared: sup/tests/test_existing.py'], self.run_check())

    def test_frozen_files_refused(self):
        text = self.valid_spec().replace('| `sup/tests/test_existing.py` | 3 | 0 |',
                                         '| `sup/tests/test_existing.py` | 3 | 0 |\n'
                                         '| `sup/tests/runtime-entry-inventory.json` | 0 | 0 |')
        text = text.replace('- `sup/tests/test_existing.py`',
                            '- `sup/tests/test_existing.py`\n'
                            '- `sup/tests/runtime-entry-inventory.json`')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['frozen file in allowed files: sup/tests/runtime-entry-inventory.json'],
                         self.run_check())

    def test_messages_are_neutralized(self):
        text = self.valid_spec().replace('| `sup/tests/test_existing.py` | 3 | 0 |',
                                         '| `' + 'x' * 300 + '` | 0 | 0 |')
        self.spec_path.write_text(text, encoding='utf-8')
        result = self.run_check()
        self.assertEqual(240, len(result[0]))
        self.assertEqual(' '.join(result[0].split()), result[0])

    def test_cli_output_and_exit_code(self):
        result = subprocess.run([sys.executable, '-I', '-B', str(Path(__file__).parents[1] /
                                     'engine/spec_preflight.py'), str(self.spec_path),
                                 str(self.root), self.ref], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, check=False,
                                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        self.assertEqual(0, result.returncode)
        self.assertEqual('spec check: ok\n', result.stdout)

    def test_cli_usage_exit_code(self):
        result = subprocess.run([sys.executable, '-I', '-B',
                                 str(Path(__file__).parents[1] / 'engine/spec_preflight.py')],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, check=False)
        self.assertEqual(2, result.returncode)
        self.assertEqual('spec check: usage: spec_preflight.py SPEC [ROOT [REF]]\n', result.stdout)


if __name__ == '__main__':
    unittest.main()
