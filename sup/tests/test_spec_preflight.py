"""Tests for the issue queue spec preflight."""
import os
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from sup.engine import spec_preflight

from sup.tests.support.spec_preflight import SpecPreflightFixture


class SpecPreflightTests(SpecPreflightFixture):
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
        later_fence = self.valid_spec() + (
            '\n## Notes\n\n```text\n- `sup/tests/not-allowed.py`\n```\n')
        self.assertEqual([], self.check_text(later_fence))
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
        text = self.valid_spec()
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

    def test_library_fallback_is_scoped_to_h2_section(self):
        text = self.valid_spec().replace(
            '```text\nnone | no generic logic is added\n```',
            'intro')
        later = text.replace(
            '## Named test', '## Later\n\n```text\nprovider | a | b\n```\n\n## Named test')
        nested = text.replace(
            'intro', 'intro\n\n### Nested details\n\n```text\nprovider | a | b\n```')
        with patch.object(spec_preflight.library_gate, 'derive_plan_rows',
                          return_value=[]):
            self.assertIsNone(spec_preflight._libraries(later))
            self.assert_value_error(
                'DEPENDENCY_REQUEST: malformed Required libraries',
                spec_preflight._libraries, nested)
            exception = text.replace(
                'intro', 'intro\n\n```text\nexception | scoped exception\n```')
            try:
                result = spec_preflight._libraries(exception)
            except ValueError as error:
                result = str(error)
            self.assertEqual(None, result)

    def test_library_rows_must_equal_table(self):
        text = self.valid_spec().replace(
            'none | no generic logic is added', 'none | unrelated row')
        self.assertEqual(['library admission rows differ from Required libraries'],
                         self.check_text(text))

    def test_named_table_required_and_errors(self):
        text = self.valid_spec().replace('| Named test | Test file |',
                                         '| Named killing test | Test file |')
        self.assertEqual(['named test table missing'], self.check_text(text))

    def test_existing_named_tests_must_exist(self):
        text = self.valid_spec().replace('Existing.test_present', 'Existing.test_absent')
        self.assertEqual(['existing named test not found: Existing.test_absent'],
                         self.check_text(text))

    def test_budget_table_shape(self):
        text = self.valid_spec().replace('| current lines | added lines |',
                                         '| lines now | added lines |')
        self.assertEqual(['file budgets table missing'], self.check_text(text))

    def test_budget_current_lines_measured(self):
        text = self.valid_spec().replace('| 3 | 0 |', '| 2 | 0 |')
        self.assertEqual(['budget current lines differ: sup/tests/test_existing.py declared 2 actual 3'],
                         self.check_text(text))

    def test_budget_file_cap(self):
        text = self.valid_spec().replace('| 3 | 0 |', '| 3 | 597 |')
        self.assertEqual([], self.check_text(text))
        text = text.replace('| 3 | 597 |', '| 3 | 598 |')
        self.assertEqual(['budget exceeds 600 lines: sup/tests/test_existing.py 601'],
                         self.check_text(text))

    def test_budget_test_added_cap(self):
        text = self.budget_spec([
            ('sup/tests/test_existing.py', 3, 500),
            ('sup/tests/test_extra.py', 0, 301)])
        self.assertEqual(['budget test added lines exceed 800: 801'],
                         self.check_text(text))

    def test_budget_blank_row_cannot_hide_an_allowed_file(self):
        self.reset_fixture()
        extra = self.root / 'sup/tests/test_extra.py'
        extra.write_text('class Extra:\n    pass\n', encoding='utf-8')
        self.ref = self.commit('add extra test')
        text = self.valid_spec().replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            '| `sup/tests/test_existing.py` | 3 | 0 |\n\n'
            '| `sup/tests/test_extra.py` | 2 | 0 |')
        text = text.replace('- `sup/tests/test_existing.py`',
                            '- `sup/tests/test_existing.py`\n- `sup/tests/test_extra.py`')
        self.assertEqual(['allowed file missing from budget: sup/tests/test_extra.py'],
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
            ('h3 inside section', self.valid_spec().replace(
                '## File budgets\n\n', '## File budgets\n\n### Details\n\n'), []),
        ]
        for name, text, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(expected, self.check_text(text))
        later = cases[-1][1]
        rows = spec_preflight._section_rows(spec_preflight._tokens(later), 'File budgets')
        self.assertEqual(1, sum(token.type == 'table_open' for token in rows))

    def test_malformed_library_row_field_count_is_refused(self):
        malformed = self.valid_spec().replace(
            'none | no generic logic is added', 'provider | api | receipt | calling_file')
        self.assertEqual(
            ['DEPENDENCY_REQUEST: malformed Required libraries'], self.check_text(malformed))

    def test_library_row_shapes_and_exception_provider(self):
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

    def test_preflight_keeps_repo_receipt_and_exact_mismatch_refusal(self):
        text = self.valid_spec().replace(
            'None: the change only wires existing in-repo helpers',
            '| need | library@version | exact API the writer must call | calling file |\n'
            '|---|---|---|---|\n'
            '| helper | repo:sup/engine/library_gate.py#derive_plan_rows | '
            'derive_plan_rows | sup/engine/spec_preflight.py |')
        text = text.replace(
            'none | no generic logic is added',
            'helper | repo:sup/engine/library_gate.py#derive_plan_rows | '
            'derive_plan_rows | source, checked 2026-12-02 | '
            'sup/engine/spec_preflight.py')
        self.assertEqual([], self.check_text(text))
        mismatch = text.replace(
            '| derive_plan_rows | sup/engine/spec_preflight.py |',
            '| other_api | sup/engine/spec_preflight.py |', 1)
        self.assertEqual(['library admission rows differ from Required libraries'],
                         self.check_text(mismatch))
        none_mismatch = self.valid_spec().replace(
            'none | no generic logic is added', 'none | unrelated row')
        self.assertEqual(['library admission rows differ from Required libraries'],
                         self.check_text(none_mismatch))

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
            ('superscript digits', self.valid_spec().replace('| 3 | 0 |', '| ³ | 0 |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | ³ | 0"]),
            ('Arabic Indic digits', self.valid_spec().replace('| 3 | 0 |', '| ٣ | 0 |'),
             ["file budgets row malformed: 'sup/tests/test_existing.py' | ٣ | 0"]),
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
            with redirect_stdout(StringIO()):
                self.assertEqual(0, spec_preflight.main(
                    [str(self.spec_path), str(self.root), self.ref]))
            check.assert_called_with(str(self.spec_path), str(self.root), self.ref)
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

    def test_main_surfaces_malformed_manifest_root(self):
        manifest = self.root / 'companion/manifest.json'
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text('[]\n', encoding='utf-8')
        entry = self.root / 'companion/file.txt'
        entry.write_text('content\n', encoding='utf-8')
        self.ref = self.commit('add malformed manifest')
        text = self.spec_for_paths(['companion/manifest.json', 'companion/file.txt'])
        self.write_spec(text)
        self.assertEqual(['companion manifest root is not an object'],
                         spec_preflight.check(self.spec_path, self.root, self.ref))
        self.assertEqual(1, spec_preflight.main([str(self.spec_path), str(self.root), self.ref]))

    def test_budget_files_equal_allowed(self):
        text = self.valid_spec().replace('| `sup/tests/test_existing.py` | 3 | 0 |',
                                         '| `sup/tests/extra.py` | 0 | 0 |')
        self.assertEqual(['budget file not in allowed files: sup/tests/extra.py'],
                         self.check_text(text))

    def test_sealed_requires_declaration(self):
        self.add_seal('sup/tests/test_existing.py')
        self.assertEqual(['sealed file not declared: sup/tests/test_existing.py'], self.run_check())

    def test_frozen_files_refused(self):
        text = self.valid_spec().replace('| `sup/tests/test_existing.py` | 3 | 0 |',
                                         '| `sup/tests/test_existing.py` | 3 | 0 |\n'
                                         '| `sup/tests/runtime-entry-inventory.json` | 0 | 0 |')
        text = text.replace('- `sup/tests/test_existing.py`',
                            '- `sup/tests/test_existing.py`\n'
                            '- `sup/tests/runtime-entry-inventory.json`')
        self.assertEqual(['frozen file in allowed files: sup/tests/runtime-entry-inventory.json'],
                         self.check_text(text))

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
