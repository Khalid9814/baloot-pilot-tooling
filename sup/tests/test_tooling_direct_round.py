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

    def exact_api_refusal(self, row, path, name):
        return [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                f'API not found in {path}: {name}']

    def test_direct_round_api_depth_and_item_boundaries(self):
        source = 'def fn(a, c):\n    pass\nfn(1, 2)\n'
        tree = self.commit('sample.py', source)
        accepted = self.row('Depth', 'p', 'fn(a, absent, c)', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [accepted]), [])
        apis = ('fn(x), absent', 'fn(x); absent', 'fn(x).absent',
                'absent, fn', 'absent; fn', 'fn, absent')
        for api in apis:
            row = self.row('Items', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]),
                                 self.exact_api_refusal(row, 'sample.py', 'absent'))

    def test_direct_round_api_qualifier_and_callable_attribute_rules(self):
        tree = self.commit('sample.py', 'loads\n')
        row = self.row('Attribute', 'p', 'missing.loads', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        tree = self.commit('chain.py', 'baz\n')
        row = self.row('Attribute', 'p', 'foo.bar.baz', 'chain.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_python_ast_name_forms(self):
        source = ('async def afunc():\n    pass\nclass Klass:\n    pass\n'
                  'def target(value=1):\n    pass\ntarget(value=1)\n'
                  'import os.path\nimport json as alias\n'
                  'from pathlib import Path as NamedPath\n')
        tree = self.commit('sample.py', source)
        accepted = ('afunc', 'Klass', 'value', 'path', 'alias', 'NamedPath')
        for api in accepted:
            row = self.row('Name', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_called_api_requires_a_call(self):
        row = self.row('Call', 'module', 'fn()', 'sample.py')
        source = 'fn\n'
        tree = self.commit('sample.py', source)
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         self.exact_api_refusal(row, 'sample.py', 'fn'))

    def test_direct_round_keyword_literal_types_and_nested_calls(self):
        source = ('def outer(**kwargs):\n    pass\ndef inner(**kwargs):\n    pass\n'
                  'outer(inner(flag=True), count=2, missing=None, enabled=True)\n'
                  'outer(count=2, missing=None)\n'
                  'def read(**kwargs):\n    pass\nread(missing=b\'|\')\n')
        tree = self.commit('sample.py', source)
        accepted = ('outer(inner(flag=True), count=2)', 'outer(missing=None)',
                    'outer(enabled=True)', 'outer(count=2, missing=None)')
        for api in accepted:
            row = self.row('Literals', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        rejected = (('outer(count=3)', 'outer(count=3)'),
                    ('outer(missing=False)', 'outer(missing=False)'),
                    ('outer(enabled=False)', 'outer(enabled=False)'),
                    ('outer(count=2.0)', 'outer(count=2.0)'),
                    ('outer(count=3, missing=None)', 'outer(count=3)'),
                    ('outer(inner(flag=False))', 'inner(flag=False)'))
        for api, detail in rejected:
            row = self.row('Literals', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]),
                                 [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                                  f'API keyword literal not found in sample.py: {detail}'])
        row = self.row('Read', 'p', r"read(missing=b'\|')", 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        row = self.row('Read', 'p', r"read(missing=b'\|x')", 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                          "API keyword literal not found in sample.py: read(missing=b'|x')"])
        row = self.row('Prose', 'p', r'a \| b', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_keyword_literal_requires_whole_value(self):
        source = 'def read(*args, **kwargs):\n    pass\nread(path)\n'
        tree = self.commit('sample.py', source)
        for api in ('read(path, missing=None if flag else 0)',
                    'read(missing=1 + 2)'):
            row = self.row('Read', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        api = 'read(missing=None)'
        row = self.row('Read', 'p', api, 'sample.py')
        self.assertEqual(
            check_admission_truth(self.root, tree, [row]),
            [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
             'API keyword literal not found in sample.py: read(missing=None)'])

    def test_direct_round_keyword_literals_do_not_cross_nested_call_depth(self):
        source = ('def outer(**kwargs):\n    pass\ndef inner(**kwargs):\n    pass\n'
                  'outer(inner(flag=True), count=2)\n')
        tree = self.commit('nested.py', source)
        api = 'outer(inner(flag=True), count=1)'
        row = self.row('Literals', 'p', api, 'nested.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                          'API keyword literal not found in nested.py: outer(count=1)'])

    def test_direct_round_shell_ignores_unparseable_lines(self):
        tree = self.commit('sample.sh', '#!/bin/sh\necho "unterminated\n')
        row = self.row('Shell', 'sh', 'absent', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         self.exact_api_refusal(row, 'sample.sh', 'absent'))

    def test_direct_round_shell_digit_and_underscore_boundaries(self):
        tree = self.commit('sample.sh', '#!/bin/sh\ntool9 tool_9 _tool tool_\n')
        row = self.row('Shell', 'sh', 'tool', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         self.exact_api_refusal(row, 'sample.sh', 'tool'))

    def test_direct_round_shell_bracketed_items_keep_following_requirements(self):
        cases = [('x[a], absent', 'x[a]\n'), ('x{a}, absent', 'x{a}\n'),
                 ('fn(x), absent', 'fn(x)\n')]
        for api, source in cases:
            with self.subTest(api=api):
                tree = self.commit('sample.sh', '#!/bin/sh\n' + source)
                row = self.row('Shell', 'sh', api, 'sample.sh')
                self.assertEqual(check_admission_truth(self.root, tree, [row]),
                                 self.exact_api_refusal(row, 'sample.sh', 'absent'))

    def test_direct_round_shell_single_bracketed_item_is_not_a_phrase(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nx\n')
        row = self.row('Shell', 'sh', 'x[a]', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_comment_rows_require_comment_only_lines(self):
        tree = self.commit('sample.py', 'value = 1  # LIBRARY_ADMISSION: Need | p | absent | r | sample.py\n')
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_comment_continuations_preserve_all_fields(self):
        source = ('# LIBRARY_ADMISSION: Need | p | absent |\n'
                  '# receipt, checked 2026-11-27 | sample.py\nvalue = 1\n')
        tree = self.commit('sample.py', source)
        row = 'Need | p | absent | receipt, checked 2026-11-27 | sample.py'
        self.assertEqual(check_admission_truth(self.root, tree),
                         self.exact_api_refusal(row, 'sample.py', 'absent'))

    def test_direct_round_comment_continuation_middle_line_is_kept(self):
        source = ('# LIBRARY_ADMISSION: Need | p |\n# absent | receipt, checked 2026-11-27 |\n'
                  '# sample.py\nvalue = 1\n')
        tree = self.commit('sample.py', source)
        row = 'Need | p | absent | receipt, checked 2026-11-27 | sample.py'
        self.assertEqual(check_admission_truth(self.root, tree),
                         self.exact_api_refusal(row, 'sample.py', 'absent'))

    def test_direct_round_comment_row_path_is_the_containing_file(self):
        source = ('# LIBRARY_ADMISSION: Need | p | absent | receipt, checked 2026-11-27 | other.py\n'
                  'value = 1\n')
        tree = self.commit('sample.py', source)
        row = 'Need | p | absent | receipt, checked 2026-11-27 | other.py'
        self.assertEqual(check_admission_truth(self.root, tree),
                         self.exact_api_refusal(row, 'sample.py', 'absent'))

    def test_direct_round_comment_row_breaks_before_next_admission_marker(self):
        source = ('# LIBRARY_ADMISSION: First | p | absent | receipt | sample.py\n'
                  '# LIBRARY_ADMISSION: Second | p | other | receipt | sample.py\nvalue = 1\n')
        tree = self.commit('sample.py', source)
        first = 'First | p | absent | receipt | sample.py'
        second = 'Second | p | other | receipt | sample.py'
        expected = [self.exact_api_refusal(first, 'sample.py', 'absent')[0],
                    self.exact_api_refusal(second, 'sample.py', 'other')[0]]
        self.assertEqual(check_admission_truth(self.root, tree), expected)

    def test_direct_round_none_rows_require_exact_shape_and_text(self):
        tree = self.commit('sample.py', 'value = 1\n')
        rows = ['none | no generic logic is added | absent | receipt | sample.py',
                'none | different text | absent | receipt | sample.py', 'only | provider']
        expected = [self.exact_api_refusal(rows[0], 'sample.py', 'absent')[0],
                    self.exact_api_refusal(rows[1], 'sample.py', 'absent')[0],
                    'DEPENDENCY_REQUEST: malformed library admission comment row in ']
        self.assertEqual(check_admission_truth(self.root, tree, rows), expected)

    def test_direct_round_exception_rows_with_api_remain_exempt_case_insensitively(self):
        tree = self.commit('sample.py', 'value = 1\n')
        rows = [self.row('exception', 'p', 'absentapi', 'sample.py'),
                'Exception | p | absentapi | receipt | sample.py',
                'EXCEPTION | p | absentapi | receipt | sample.py']
        self.assertEqual(check_admission_truth(self.root, tree, rows), [])

    def test_direct_round_python_phrase_is_not_a_shell_requirement(self):
        tree = self.commit('sample.py', 'import json\njson.loads("{}")\n')
        row = self.row('Need', 'p', 'git rev-parse', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_tree_walk_ignores_non_source_files(self):
        tree = self.commit('README.md', '# documentation [\n')
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_body_refusals_precede_comment_refusals(self):
        source = ('# LIBRARY_ADMISSION: Comment | p | comment_missing | receipt | sample.py\n'
                  'value = 1\n')
        tree = self.commit('sample.py', source)
        body = self.row('Body', 'p', 'body_missing', 'sample.py')
        comment = 'Comment | p | comment_missing | receipt | sample.py'
        expected = [self.exact_api_refusal(body, 'sample.py', 'body_missing')[0],
                    self.exact_api_refusal(comment, 'sample.py', 'comment_missing')[0]]
        self.assertEqual(check_admission_truth(self.root, tree, [body]), expected)

    def test_direct_round_tree_refusal_order_is_sorted_by_path(self):
        names = ('a', 'b', 'c', 'd', 'e', 'f', 'g', 'h')
        rows = []
        for name in names:
            path = f'{name}.py'
            source = (f'# LIBRARY_ADMISSION: {name} | p | {name}_missing | '
                      f'receipt | {path}\nvalue = 1\n')
            file_path = self.root / path
            file_path.write_text(source, encoding='utf-8')
            rows.append((name, path))
        self.git('add', '--all')
        self.git('commit', '-qm', 'ordered fixtures')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        expected = []
        for name, path in rows:
            row = f'{name} | p | {name}_missing | receipt | {path}'
            expected.extend(self.exact_api_refusal(row, path, f'{name}_missing'))
        self.assertEqual(check_admission_truth(self.root, tree), expected)

    def test_direct_round_api_skips_only_names_inside_parentheses(self):
        tree = self.commit('sample.py', 'value = 1\n')
        row = self.row('Operator', 'p', '+', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_qualified_middle_name_is_not_required(self):
        tree = self.commit('sample.py', 'baz\n')
        row = self.row('Attribute', 'p', 'foo.bar.baz', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_literal_scan_stops_at_each_call_close(self):
        source = 'def fn():\n    pass\ndef absent(**kwargs):\n    pass\nfn()\nabsent(k=1)\n'
        tree = self.commit('sample.py', source)
        api = 'fn(), absent(k=1)'
        row = self.row('Calls', 'p', api, 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_literal_assertions_cover_none_and_true_mismatches(self):
        source = ('def fn(**kwargs):\n    pass\nfn(missing=False, enabled=False)\n')
        tree = self.commit('sample.py', source)
        cases = [('fn(missing=None)', 'fn(missing=None)'),
                 ('fn(enabled=True)', 'fn(enabled=True)')]
        for api, detail in cases:
            row = self.row('Literal', 'p', api, 'sample.py')
            with self.subTest(api=api):
                self.assertEqual(check_admission_truth(self.root, tree, [row]),
                                 [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                                  f'API keyword literal not found in sample.py: {detail}'])

    def test_direct_round_keyword_literal_must_match_keyword_name(self):
        source = 'def fn(**kwargs):\n    pass\nfn(other=1)\n'
        tree = self.commit('sample.py', source)
        api = 'fn(count=1)'
        row = self.row('Literal', 'p', api, 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                          'API keyword literal not found in sample.py: fn(count=1)'])

    def test_direct_round_literal_tokens_must_be_name_calls(self):
        tree = self.commit('sample.py', 'foo = 1\n')
        api = 'foo, +(value=1)'
        row = self.row('Operator', 'p', api, 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_shell_name_cannot_start_after_a_digit(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nx9tool\n')
        row = self.row('Shell', 'p', 'tool', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]),
                         self.exact_api_refusal(row, 'sample.sh', 'tool'))

    def test_direct_round_inline_shell_admission_text_is_not_a_row(self):
        source = '#!/bin/sh\nprintf ok # LIBRARY_ADMISSION: Need | p | absent | r | sample.sh\n'
        tree = self.commit('sample.sh', source)
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_comment_continuation_can_end_at_eof(self):
        source = ('# LIBRARY_ADMISSION: Need | p | absent |\n'
                  '# receipt, checked 2026-11-27 | sample.py')
        tree = self.commit('sample.py', source)
        row = 'Need | p | absent | receipt, checked 2026-11-27 | sample.py'
        self.assertEqual(check_admission_truth(self.root, tree),
                         self.exact_api_refusal(row, 'sample.py', 'absent'))

    def test_direct_round_none_wording_is_required_for_exemption(self):
        tree = self.commit('sample.py', 'value = 1\n')
        rows = ['none | other']
        expected = ['DEPENDENCY_REQUEST: malformed library admission comment row in ']
        self.assertEqual(check_admission_truth(self.root, tree, rows), expected)

    def test_direct_round_python_admission_rows_use_python_requirements(self):
        source = 'def fn(**kwargs):\n    pass\nfn(k=2)\n'
        tree = self.commit('sample.py', source)
        api = '(fn(k=1)) prose'
        row = self.row('Python', 'p', api, 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_non_source_tree_files_are_not_parsed(self):
        tree = self.commit('README.md', 'not: valid: python [\n')
        self.assertEqual(check_admission_truth(self.root, tree), [])

    def test_direct_round_refuses_unused_csv_reader_admission(self):
        tree = self.commit('sup/decision_inventory.py', 'import csv\n')
        row = self.row('CSV rows', 'csv', 'csv.reader', 'sup/decision_inventory.py')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                    'API not found in sup/decision_inventory.py: reader']
        self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)

    def test_direct_round_refuses_unused_test_api_admissions(self):
        tree = self.commit('sup/tests/sample.py', 'import tempfile\nimport unittest\n')
        rows = [self.row('Subcases', 'unittest', 'unittest.subTest', 'sup/tests/sample.py'),
                self.row('Temporary paths', 'tempfile', 'tempfile.TemporaryDirectory',
                         'sup/tests/sample.py')]
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {rows[0]} | '
                    'API not found in sup/tests/sample.py: subTest',
                    f'DEPENDENCY_REQUEST: untrue library admission row: {rows[1]} | '
                    'API not found in sup/tests/sample.py: TemporaryDirectory']
        self.assertEqual(check_admission_truth(self.root, tree, rows), expected)

    def test_direct_round_refuses_stale_in_file_admission_comment(self):
        source = ("# LIBRARY_ADMISSION: Read bytes | pathlib | read(missing=b'') | "
                  "receipt, checked 2026-11-27 | sample.py\n"
                  'def read(path, missing=None):\n    return path\n')
        source += "read('p', missing=None)\n"
        tree = self.commit('sample.py', source)
        row = "Read bytes | pathlib | read(missing=b'') | receipt, checked 2026-11-27 | sample.py"
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                    "API keyword literal not found in sample.py: read(missing=b'')"]
        self.assertEqual(check_admission_truth(self.root, tree), expected)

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
        candidate_path = self.root / 'sup' / 'engine' / 'direct_round_gate.py'
        candidate_path.parent.mkdir(parents=True, exist_ok=True)
        candidate_path.write_bytes(source_path.read_bytes())
        self.git('add', '--', 'sup/engine/direct_round_gate.py')
        self.git('commit', '-qm', 'direct round gate candidate')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        row = self.row('Named paths', 'pathlib', 'Path, Path.with_name',
                       'sup/engine/direct_round_gate.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        false_row = self.row('Named paths', 'pathlib', 'Path, Path.does_not_exist',
                             'sup/engine/direct_round_gate.py')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {false_row} | '
                    'API not found in sup/engine/direct_round_gate.py: does_not_exist']
        self.assertEqual(check_admission_truth(self.root, tree, [false_row]), expected)

    def test_direct_round_checks_repository_helper_admission_reference(self):
        tree = self.commit('sample.py', 'def used():\n    pass\n')
        row = self.row('Helper', 'repo:src/helpers.py#used', 'used', 'sample.py')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        absent = self.row('Helper', 'repo:src/helpers.py#missing', 'missing', 'sample.py')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {absent} | '
                    'API not found in sample.py: missing']
        self.assertEqual(check_admission_truth(self.root, tree, [absent]), expected)

    def test_direct_round_checks_shell_admission_with_shlex(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nprintf ok\n')
        absent = self.row('Shell output', 'printf', 'print', 'sample.sh')
        present = self.row('Shell output', 'printf', 'printf', 'sample.sh')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {absent} | '
                    'API not found in sample.sh: print']
        self.assertEqual(check_admission_truth(self.root, tree, [absent]), expected)
        missing = self.row('Shell output', 'printf', 'printfs', 'sample.sh')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {missing} | '
                    'API not found in sample.sh: printfs']
        self.assertEqual(check_admission_truth(self.root, tree, [missing]), expected)
        self.assertEqual(check_admission_truth(self.root, tree, [present]), [])

    def test_direct_round_shell_boundary_match_accepts_command_substitution(self):
        tree = self.commit('sample.sh', '#!/bin/sh\nout=$(printf ok)\n')
        row = self.row('Shell output', 'printf', 'printf', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_shell_phrase_matches_internal_whitespace(self):
        tree = self.commit('sample.sh', '#!/bin/sh\ngit rev-parse HEAD\na | b\n')
        row = self.row('Git revision', 'git', 'git rev-parse', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])
        row = self.row('Shell pipeline', 'shell', r'a \| b', 'sample.sh')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), [])

    def test_direct_round_shell_phrase_refuses_absent_command(self):
        tree = self.commit('sample.sh', '#!/bin/sh\ngit status\n')
        row = self.row('Git revision', 'git', 'git rev-parse', 'sample.sh')
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: {row} | '
                    'API not found in sample.sh: git rev-parse']
        self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)

    def test_direct_round_collects_shell_comment_admission_rows(self):
        source = ('#!/bin/sh\n'
                  '# LIBRARY_ADMISSION: Shell output | printf | print | '
                  'receipt, checked 2026-11-27 | sample.sh\n'
                  'printf ok\n')
        tree = self.commit('sample.sh', source)
        expected = [f'DEPENDENCY_REQUEST: untrue library admission row: '
                    'Shell output | printf | print | receipt, checked 2026-11-27 | sample.sh | '
                    'API not found in sample.sh: print']
        self.assertEqual(check_admission_truth(self.root, tree), expected)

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
        expected = [f'DEPENDENCY_REQUEST: library admission API cannot be tokenized: {row}']
        self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)

    def test_direct_round_refuses_unsupported_unparseable_or_missing_calling_file(self):
        tree = self.commit('sample.py', 'value = 1\n')
        cases = [('sample.yml', 'DEPENDENCY_REQUEST: unsupported calling file language: sample.yml'),
                 ('broken.py', 'DEPENDENCY_REQUEST: calling file missing from candidate tree: broken.py')]
        for path, refusal in cases:
            with self.subTest(path=path):
                row = self.row('Need', 'module', 'api', path)
                self.assertEqual(check_admission_truth(self.root, tree, [row]), [refusal])
        broken = self.commit('broken.py', 'def nope(:\n')
        row = self.row('Need', 'module', 'api', 'broken.py')
        refusal = 'DEPENDENCY_REQUEST: calling file cannot be parsed: broken.py'
        self.assertEqual(check_admission_truth(self.root, broken, [row]), [refusal, refusal])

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
        expected = ['DEPENDENCY_REQUEST: calling file cannot be parsed: sample.py']
        self.assertEqual(check_admission_truth(self.root, tree, body_rows=()), expected)

    def test_direct_round_refuses_comment_rows_when_python_cannot_be_parsed(self):
        invalid_sources = [
            ('indentation', '  value = 1\n value = 2\n'),
            ('syntax', 'value = 1 2\n'),
        ]
        for name, source_body in invalid_sources:
            with self.subTest(kind=name):
                tree = self.commit('sample.py', source_body)
                expected = ['DEPENDENCY_REQUEST: calling file cannot be parsed: sample.py']
                self.assertEqual(check_admission_truth(self.root, tree, body_rows=()), expected)

    def test_direct_round_refuses_comment_admission_when_python_cannot_be_decoded(self):
        path = 'sample.py'
        file_path = self.root / path
        file_path.write_bytes(
            b'# LIBRARY_ADMISSION: JSON | json | json.loads | '
            b'receipt, checked 2026-11-27 | sample.py\n\xff')
        self.git('add', '--', path)
        self.git('commit', '-qm', 'fixture')
        tree = self.git('rev-parse', 'HEAD').decode().strip()
        expected = ['DEPENDENCY_REQUEST: calling file cannot be parsed: sample.py']
        self.assertEqual(check_admission_truth(self.root, tree, body_rows=()), expected)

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
        expected = self.exact_api_refusal(row, 'sample.py', 'reader')
        self.assertEqual(check_admission_truth(self.root, tree, [row]), expected)


if __name__ == '__main__':
    unittest.main()
