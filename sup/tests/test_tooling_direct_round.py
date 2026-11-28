"""Direct-round admission truth tests."""
# LIBRARY_ADMISSION: Test fixtures and paths | pathlib |
#   Path, Path.mkdir, Path.write_text, Path.write_bytes, Path.read_bytes |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-27 | sup/tests/test_tooling_direct_round.py
# LIBRARY_ADMISSION: Test process execution | subprocess | run, PIPE |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-27 | sup/tests/test_tooling_direct_round.py
# LIBRARY_ADMISSION: Test temporary directories | tempfile | TemporaryDirectory |
#   Python 3.12 Library Reference, tempfile, checked 2026-11-27 | sup/tests/test_tooling_direct_round.py
# LIBRARY_ADMISSION: Test assertions and subcases | unittest | TestCase, subTest |
#   Python 3.12 Library Reference, unittest, checked 2026-11-27 | sup/tests/test_tooling_direct_round.py

import subprocess
import tempfile
import unittest
from pathlib import Path

from sup.engine.direct_round_gate import check_admission_truth


class DirectRoundTruthTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')

    def git(self, *args):
        result = subprocess.run(['git', *args], cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return result.stdout

    def commit(self, path, source):
        file_path = self.root / path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(source, encoding='utf-8')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def row(self, need, provider, api, path):
        return f'{need} | {provider} | {api} | test receipt, checked 2026-11-27 | {path}'

    def test_direct_round_refuses_unused_csv_reader_admission(self):
        tree = self.commit('sup/decision_inventory.py', 'import csv\n')
        row = self.row('CSV rows', 'csv', 'csv.reader', 'sup/decision_inventory.py')
        refusals = check_admission_truth(self.root, tree, [row])
        self.assertIn('untrue library admission row', refusals[0])
        self.assertIn('reader', refusals[0])

    def test_direct_round_refuses_unused_test_api_admissions(self):
        tree = self.commit('sup/tests/sample.py', 'import tempfile\nimport unittest\n')
        rows = [self.row('Subcases', 'unittest', 'unittest.subTest', 'sup/tests/sample.py'),
                self.row('Temporary paths', 'tempfile', 'tempfile.TemporaryDirectory',
                         'sup/tests/sample.py')]
        refusals = check_admission_truth(self.root, tree, rows)
        self.assertEqual(len(refusals), 2)
        self.assertIn('subTest', refusals[0])
        self.assertIn('TemporaryDirectory', refusals[1])

    def test_direct_round_refuses_stale_in_file_admission_comment(self):
        source = ("# LIBRARY_ADMISSION: Read bytes | pathlib | read(missing=b'') | "
                  "receipt, checked 2026-11-27 | sample.py\n"
                  'def read(path, missing=None):\n    return path\n')
        source += "read('p', missing=None)\n"
        tree = self.commit('sample.py', source)
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(len(refusals), 1)
        self.assertTrue(refusals[0].endswith(
            "| API keyword literal not found in sample.py: read(missing=b'')"))

    def test_direct_round_accepts_true_body_and_comment_admissions(self):
        source = ('# LIBRARY_ADMISSION: JSON | json | json.loads | receipt, checked '
                  '2026-11-27 | sample.py\nimport json\nvalue = json.loads("{}")\n')
        tree = self.commit('sample.py', source)
        row = self.row('JSON', 'json', 'json.loads', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_accepts_pathlib_path_with_name_admission(self):
        source = ('# LIBRARY_ADMISSION: Named paths | pathlib | Path, Path.with_name | '
                  'Python 3.12 Library Reference, pathlib, checked 2026-11-27 | sample.py\n'
                  'from pathlib import Path\n'
                  "Path('module.py').with_name('helper.py')\n")
        tree = self.commit('sample.py', source)
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(refusals, [])
        row = self.row('Named paths', 'pathlib', 'Path, Path.with_name', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_gate_admits_its_pathlib_calls(self):
        source_path = Path(__file__).parents[1] / 'engine' / 'direct_round_gate.py'
        source = source_path.read_text(encoding='utf-8')
        self.assertIn('pathlib | Path, Path.with_name', source)
        self.assertIn('| sup/engine/direct_round_gate.py', source)

    def test_direct_round_checks_repository_helper_admission_reference(self):
        tree = self.commit('sample.py', 'def used():\n    pass\n')
        row = self.row('Helper', 'repo:src/helpers.py#used', 'used', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        absent = self.row('Helper', 'repo:src/helpers.py#missing', 'missing', 'sample.py')
        self.assertIn('missing', check_admission_truth(self.root, tree, [absent])[0])

    def test_direct_round_checks_shell_admission_with_shlex(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nprintf ok\n')
        absent = self.row('Shell output', 'printf', 'print', 'sample.sh')
        present = self.row('Shell output', 'printf', 'printf', 'sample.sh')
        self.assertIn('print', check_admission_truth(self.root, tree, [absent])[0])
        missing = self.row('Shell output', 'printf', 'printfs', 'sample.sh')
        self.assertIn('printfs', check_admission_truth(self.root, tree, [missing])[0])
        self.assertEqual(check_admission_truth(self.root, tree, [present]), [])

    def test_direct_round_shell_boundary_match_accepts_command_substitution(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nout=$(printf ok)\n')
        row = self.row('Shell output', 'printf', 'printf', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_shell_phrase_matches_internal_whitespace(self):
        tree = self.commit('sample.sh', '#!/bin/sh\ngit rev-parse HEAD\n')
        row = self.row('Git revision', 'git', 'git rev-parse', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_shell_phrase_refuses_absent_command(self):
        tree = self.commit('sample.sh', '#!/bin/sh\ngit status\n')
        row = self.row('Git revision', 'git', 'git rev-parse', 'sample.sh')
        refusal = check_admission_truth(self.root, tree, [row])[0]
        self.assertIn('API not found in sample.sh: git rev-parse', refusal)

    def test_direct_round_collects_shell_comment_admission_rows(self):
        source = ('#!/bin/sh\n'
                  '# LIBRARY_ADMISSION: Shell output | printf | print | '
                  'receipt, checked 2026-11-27 | sample.sh\n'
                  'printf ok\n')
        tree = self.commit('sample.sh', source)
        refusals = check_admission_truth(self.root, tree)
        self.assertEqual(len(refusals), 1)
        self.assertTrue(refusals[0].endswith('API not found in sample.sh: print'))

    def test_direct_round_api_name_extraction_rules(self):
        from sup.engine.direct_round_gate import _python_truth

        source = ('from jsonschema import Draft202012Validator\n'
                  'def run(schema, value):\n'
                  '    return Draft202012Validator(schema).iter_errors(value)\n'
                  'import json\njson.loads("{}")\njson.dumps({})\n'
                  'import sys\nsys.executable\n'
                  'def checkpoint_head(path, read=None):\n    return read\n'
                  'read(path, limit, missing=None)\n'
                  'checkpoint_head(path, read=lambda: None)\n'
                  '_git(root, *args)\n')
        self.assertIsNone(_python_truth(source, 'Draft202012Validator(schema).iter_errors(value)'))
        self.assertIsNone(_python_truth(source, 'json.loads, json.dumps'))
        self.assertIsNone(_python_truth(source, 'sys.executable'))
        self.assertIsNone(_python_truth(source, 'injected _git(root, *args) for diff and show'))
        self.assertIsNone(_python_truth(source, 'checkpoint_head(path, read=...)'))
        self.assertEqual(_python_truth(source, "read(path, limit, missing=b'')"),
                         "API keyword literal not found: read(missing=b'')")

    def test_direct_round_api_slash_join_has_no_requirement(self):
        from sup.engine.direct_round_gate import _python_truth

        source = 'value = 1\n'
        self.assertIsNone(_python_truth(source, 'loads/dumps'))

    def test_direct_round_file_checks_apply_without_requirements(self):
        tree = self.commit('sample.py', 'value = 1\n')
        prose = self.row('Need', 'module', 'documentation only', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [prose]), [])
        cases = (('sample.yml', 'unsupported calling file language'),
                 ('absent.py', 'calling file missing from candidate tree'))
        for path, reason in cases:
            with self.subTest(path=path):
                row = self.row('Need', 'module', 'documentation only', path)
                expected = [f'DEPENDENCY_REQUEST: {reason}: {path}']
                self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)

    def test_direct_round_shell_items_and_boundaries(self):
        source = '#!/bin/sh\nmyprintf ok\ngit  rev-parse HEAD\nx=$(python3 -c "json.dumps(rows, sort_keys=True)")\n'
        tree = self.commit('sample.sh', source)
        accepted = ('json.dumps(rows, sort_keys=True)', 'git   rev-parse', 'myprintf; git rev-parse',
                    'a b/c')
        for api in accepted:
            with self.subTest(api=api):
                row = self.row('Shell', 'sh', api, 'sample.sh')
                self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        refused = (('printf', 'printf'), ('myprintf; status', 'status'),
                   ('myprintf, status, git rev-parse', 'status'),
                   ('rev-parse HEAD git', 'rev-parse HEAD git'), ('HEAD x', 'HEAD x'))
        for api, missing in refused:
            with self.subTest(api=api):
                row = self.row('Shell', 'sh', api, 'sample.sh')
                expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                            f'API not found in sample.sh: {missing}']
                self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)

    def test_direct_round_reports_untokenizable_api_field(self):
        tree = self.commit('sample.py', 'value = 1\n')
        row = self.row('Need', 'module', 'loads(', 'sample.py')
        refusal = check_admission_truth(self.root, tree, [row])[0]
        self.assertIn('library admission API cannot be tokenized', refusal)

    def test_direct_round_refuses_unsupported_unparseable_or_missing_calling_file(self):
        tree = self.commit('sample.py', 'value = 1\n')
        cases = [('sample.yml', 'unsupported calling file language'),
                 ('broken.py', 'calling file missing from candidate tree')]
        for path, message in cases:
            with self.subTest(path=path):
                row = self.row('Need', 'module', 'api', path)
                self.assertIn(message, check_admission_truth(self.root, tree, [row])[0])
        broken = self.commit('broken.py', 'def nope(:\n')
        row = self.row('Need', 'module', 'api', 'broken.py')
        self.assertIn('calling file cannot be parsed',
                      check_admission_truth(self.root, broken, [row])[0])

    def test_direct_round_skips_none_and_exception_rows(self):
        tree = self.commit('sample.py', 'value = 1\n')
        rows = ['none | no generic logic is added',
                self.row('exception', 'exception', '', 'sample.py')]
        self.assertEqual(check_admission_truth(self.root, tree, rows), [])

    def test_direct_round_refuses_comment_admission_when_python_cannot_be_parsed(self):
        source = ('# LIBRARY_ADMISSION: JSON | json | json.loads | '
                  'receipt, checked 2026-11-27 | sample.py\n'
                  'value = "unterminated\n')
        tree = self.commit('sample.py', source)
        refusals = check_admission_truth(self.root, tree, body_rows=())
        self.assertEqual(len(refusals), 1)
        self.assertIn('calling file cannot be parsed: sample.py', refusals[0])

    def test_direct_round_refuses_comment_rows_when_python_cannot_be_parsed(self):
        invalid_sources = [
            ('indentation', '  value = 1\n value = 2\n'),
            ('syntax', 'value = 1 2\n'),
        ]
        for name, source_body in invalid_sources:
            with self.subTest(kind=name):
                tree = self.commit('sample.py', source_body)
                refusals = check_admission_truth(self.root, tree, body_rows=())
                self.assertEqual(len(refusals), 1)
                self.assertIn('calling file cannot be parsed: sample.py', refusals[0])

    def test_direct_round_refuses_comment_admission_when_python_cannot_be_decoded(self):
        path = 'sample.py'
        file_path = self.root / path
        file_path.write_bytes(
            b'# LIBRARY_ADMISSION: JSON | json | json.loads | '
            b'receipt, checked 2026-11-27 | sample.py\n\xff')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'fixture')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        refusals = check_admission_truth(self.root, tree, body_rows=())
        self.assertEqual(len(refusals), 1)
        self.assertIn('calling file cannot be parsed: sample.py', refusals[0])

    def test_direct_round_ignores_admission_text_inside_string_literals(self):
        source_path = Path(__file__).parents[1] / 'sync_dispatch.py'
        source = source_path.read_bytes()
        target = self.root / 'sup' / 'sync_dispatch.py'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source)
        self.git('add', '--', 'sup/sync_dispatch.py')
        self.git('commit', '-qm', 'fixture')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_truth_reads_candidate_tree_not_worktree(self):
        tree = self.commit('sample.py', 'import csv\n')
        (self.root / 'sample.py').write_text('import csv\ncsv.reader([])\n', encoding='utf-8')
        row = self.row('CSV', 'csv', 'csv.reader', 'sample.py')
        self.assertIn('reader', check_admission_truth(self.root, tree, [row])[0])


if __name__ == '__main__':
    unittest.main()
