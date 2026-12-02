"""Tests for the issue queue spec preflight."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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
                'none | no generic logic is added\n\n'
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

    def test_library_section_missing_or_duplicated(self):
        self.spec_path.write_text(self.valid_spec().replace('## LIBRARY_ADMISSION',
                                                            '## Library info'), encoding='utf-8')
        self.assertEqual(['LIBRARY_ADMISSION section missing or duplicated'], self.run_check())

    def test_library_rows_must_equal_table(self):
        text = self.valid_spec().replace('## LIBRARY_ADMISSION\n\n'
                                         'none | no generic logic is added',
                                         '## LIBRARY_ADMISSION\n\nnone | unrelated row')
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
        text = self.valid_spec().replace('| 3 | 0 |', '| 3 | 598 |')
        self.spec_path.write_text(text, encoding='utf-8')
        self.assertEqual(['budget exceeds 600 lines: sup/tests/test_existing.py 601'],
                         self.run_check())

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
