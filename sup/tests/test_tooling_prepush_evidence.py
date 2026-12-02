"""Mutation receipt parsing, binding and CLI tests."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / 'sup' / 'engine' / 'prepush_evidence.py'
spec = importlib.util.spec_from_file_location('prepush_evidence', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BASE = '1' * 40
TREE = '2' * 40
TABLE = ('| Mutation | Named killing test |\n|---|---|\n'
         '| MUT_A / MUT_B: remove check | test_one, Case.test_two, `test_three` |\n')
INPUT_OBJ = {'mutations': [
    {'id': 'MUT_A', 'path': 'x.py', 'old': 'old', 'new': 'new',
     'test': 'sup.tests.test_sample.Case.test_one'},
    {'id': 'MUT_B', 'path': 'x.py', 'old': 'old', 'new': 'new',
     'test': 'sup.tests.test_sample.Case.test_two'}], 'tests': ['sup.tests.test_sample']}
INPUT = json.dumps(INPUT_OBJ)
RESULT = 'id | result\n-- | ------\nMUT_A | killed\nMUT_B | killed\n'


class PrepushEvidence(unittest.TestCase):
    def assertRefused(self, expected, function, *args):
        with self.assertRaises(ValueError) as caught:
            function(*args)
        self.assertEqual(str(caught.exception), expected)

    def test_read_absent_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertRefused('prepush table absent', module.read_text,
                               Path(folder) / 'absent', 'table')
            self.assertRefused('prepush kind malformed', module.read_text,
                               Path(folder) / 'absent', 'other')

    def test_read_symlink_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'target'
            target.write_text(TABLE)
            link = Path(folder) / 'link'
            link.symlink_to(target)
            self.assertRefused('prepush table is a symlink', module.read_text, link, 'table')
            dangling = Path(folder) / 'dangling'
            dangling.symlink_to(Path(folder) / 'missing')
            self.assertRefused('prepush table is a symlink', module.read_text, dangling, 'table')

    def test_read_directory_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertRefused('prepush table is not regular', module.read_text, folder, 'table')

    def test_read_fifo_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            fifo = Path(folder) / 'fifo'
            os.mkfifo(fifo)
            outcome = []
            thread = threading.Thread(target=lambda: self._capture_read(outcome, fifo), daemon=True)
            thread.start()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(outcome, ['prepush table is not regular'])

    @staticmethod
    def _capture_read(outcome, path):
        try:
            module.read_text(path, 'table')
        except ValueError as exc:
            outcome.append(str(exc))

    def test_read_cap_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'data'
            for kind, limit in module.LIMITS.items():
                with self.subTest(kind=kind):
                    path.write_bytes(b'x' * limit)
                    self.assertEqual(len(module.read_text(path, kind)), limit)
                    path.write_bytes(b'x' * (limit + 1))
                    self.assertRefused('prepush ' + kind + ' too large', module.read_text, path, kind)

    def test_read_limits_literal(self):
        self.assertEqual(module.LIMITS, {
            'table': 262144, 'input': 1048576, 'result': 65536, 'receipt': 65536})

    def test_read_utf8_refused(self):
        valid = json.dumps({'mutations': [], 'tests': ['x']}).encode()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'input'
            path.write_bytes(valid)
            self.assertEqual(module.read_text(path, 'input'), valid.decode())
            path.write_bytes(valid.replace(b'"x"', b'"x\xff"'))
            self.assertRefused('prepush input is not utf-8', module.read_text, path, 'input')
            path.write_bytes(json.dumps({'mutations': [], 'tests': ['x']}).encode('utf-16'))
            self.assertRefused('prepush input is not utf-8', module.read_text, path, 'input')

    def test_json_shape_refused(self):
        for text in ('[1]', 'null', '{', '[' * 20000 + ']' * 20000):
            with self.subTest(text=text[:10]):
                self.assertRefused('prepush input malformed', module.load_json, text, 'input')
                self.assertRefused('prepush receipt malformed', module.load_json, text, 'receipt')

    def test_table_parses_ids_and_tests(self):
        self.assertEqual(module.parse_table(TABLE), {
            'MUT_A': ['test_one', 'test_two', 'test_three'],
            'MUT_B': ['test_one', 'test_two', 'test_three']})

    def test_table_parser_skips_unrelated_tokens_without_skipping_table(self):
        self.assertEqual(module.parse_table('Preamble text.\n\n' + TABLE), {
            'MUT_A': ['test_one', 'test_two', 'test_three'],
            'MUT_B': ['test_one', 'test_two', 'test_three']})

    def test_table_header_and_cell_normalization_preserves_meaning(self):
        text = ('| mutation | Named killing test |\n|---|---|\n'
                '| MUT_A / MUT_B: remove check | `Case.test_one`, test_two |')
        self.assertEqual(module.parse_table(text), {
            'MUT_A': ['test_one', 'test_two'],
            'MUT_B': ['test_one', 'test_two']})
        self.assertEqual(module.parse_table(text, preserve_qualifiers=True), {
            'MUT_A': ['Case.test_one', 'test_two'],
            'MUT_B': ['Case.test_one', 'test_two']})

    def test_table_ambiguous_columns_refused_even_after_valid_table(self):
        ambiguous = ('| Mutation | Named killing test | Killing test |\n|---|---|---|\n'
                     '| MUT_B | test_two | test_two |')
        recognized_only = (
            '| X | Named killing test |\n|---|---|\n| x | test_two |',
            '| Mutation | Description |\n|---|---|\n| MUT_B | test_two |',
            '| Mutation | ID | Description |\n|---|---|---|\n| MUT_B | MUT_B | test_two |')
        self.assertRefused('prepush table missing', module.parse_table, TABLE + '\n' + ambiguous)
        for invalid in recognized_only:
            with self.subTest(invalid=invalid):
                self.assertRefused('prepush table missing', module.parse_table,
                                   TABLE + '\n' + invalid)

    def test_qualified_table_test_binds_class_and_digest(self):
        table = ('| Mutation | Named killing test |\n|---|---|\n'
                 '| MUT_A | ExpectedCase.test_one |')
        input_obj = {'mutations': [
            {'id': 'MUT_A', 'test': 'sup.tests.test_sample.ExpectedCase.test_one'}],
            'tests': ['sup.tests.test_sample']}
        receipt = module.build(BASE, TREE, table, json.dumps(input_obj),
                               'id | result\n-- | ------\nMUT_A | killed\n')
        changed_class = table.replace('ExpectedCase', 'OtherCase')
        changed_input = json.dumps({
            'mutations': [{'id': 'MUT_A',
                           'test': 'sup.tests.test_sample.OtherCase.test_one'}],
            'tests': ['sup.tests.test_sample']})
        changed_receipt = module.build(BASE, TREE, changed_class, changed_input,
                                       'id | result\n-- | ------\nMUT_A | killed\n')
        self.assertNotEqual(receipt['table'], changed_receipt['table'])
        unrelated_input = json.dumps({
            'mutations': [{'id': 'MUT_A',
                           'test': 'sup.tests.test_sample.UnrelatedCase.test_one'}],
            'tests': ['sup.tests.test_sample']})
        self.assertRefused('prepush test not named in table: MUT_A', module.build,
                           BASE, TREE, table, unrelated_input,
                           'id | result\n-- | ------\nMUT_A | killed\n')
        self.assertRefused('prepush test not named in table: MUT_A', module.bind,
                           {'MUT_A': ['ExpectedCase.test_one']},
                           {'MUT_A': 'sup.tests.test_sample.test_one'},
                           {'MUT_A': 'killed'})

    def test_table_missing_refused(self):
        self.assertRefused('prepush table missing', module.parse_table, 'plain text')
        self.assertRefused('prepush table missing', module.parse_table,
                           '| X | Named killing test |\n|---|---|\n| MUT_A | test_a |')
        for text in (
                '| Mutation | Named killing test | Killing test |\n|---|---|---|\n| X | test_a | test_a |',
                '| Mutation | ID | Named killing test |\n|---|---|---|\n| X | X | test_a |'):
            with self.subTest(text=text):
                self.assertRefused('prepush table missing', module.parse_table, text)

    def test_table_rows_refused(self):
        for row in ('| MUT_A | test_one | extra |', '| MUT_A |'):
            text = '| Mutation | Named killing test |\n|---|---|\n' + row
            with self.subTest(row=row):
                self.assertRefused('prepush table malformed rows', module.parse_table, text)
        self.assertRefused('prepush table malformed rows', module.parse_table,
                           '| Mutation | Named killing test |\n|---|---|')

    def test_table_test_name_refused(self):
        for name in ('', 'bad name'):
            text = '| Mutation | Named killing test |\n|---|---|\n| MUT_A | ' + name + ' |'
            with self.subTest(name=name):
                self.assertRefused('prepush table malformed test', module.parse_table, text)

    def test_table_id_refused(self):
        for ident in ('lower', 'M' * 65):
            text = '| Mutation | Named killing test |\n|---|---|\n| ' + ident + ' | test_one |'
            with self.subTest(ident=ident):
                self.assertRefused('prepush table malformed id', module.parse_table, text)
        duplicated = TABLE + '\n| Mutation | Named killing test |\n|---|---|\n| MUT_A | test_one |'
        self.assertRefused('prepush table malformed id', module.parse_table, duplicated)

    def test_input_rows_refused(self):
        self.assertRefused('prepush input malformed', module.parse_input, '{')
        samples = [
            {'mutations': [], 'tests': ['sup.tests.test_sample']},
            {'mutations': INPUT_OBJ['mutations'], 'tests': 'x'},
            {'mutations': [None], 'tests': ['sup.tests.test_sample']},
            {'mutations': [{'id': 1, 'test': 'x'}], 'tests': ['sup.tests.test_sample']},
            {'mutations': [{'id': 'MUT_A', 'test': 'bad'}], 'tests': ['sup.tests.test_sample']},
            {'mutations': [INPUT_OBJ['mutations'][0], INPUT_OBJ['mutations'][0]],
             'tests': ['sup.tests.test_sample']},
            {'mutations': [INPUT_OBJ['mutations'][0]], 'tests': ['sup.tests.other']},
        ]
        for value in samples:
            with self.subTest(value=value):
                expected = ('prepush input malformed' if not value['mutations'] or
                                   not isinstance(value['tests'], list) else
                                   ('prepush input row malformed: ' + str(
                                       value['mutations'][0].get('id', ''))
                                    if isinstance(value['mutations'][0], dict) else
                                    'prepush input malformed'))
                if value['mutations'] and isinstance(value['mutations'][0], dict) and not isinstance(
                        value['mutations'][0].get('id'), str):
                    expected = 'prepush input malformed'
                self.assertRefused(expected, module.parse_input, json.dumps(value))

    def test_input_tests_reject_non_strings(self):
        text = json.dumps({'mutations': [INPUT_OBJ['mutations'][0]],
                           'tests': [1, 'sup.tests.test_sample']})
        self.assertRefused('prepush input malformed', module.parse_input, text)

    def test_input_test_paths_are_anchored(self):
        for test, module_name in (
                ('sup.tests.test_sample.Case.notatest', 'sup.tests.test_sample'),
                ('sup.tests.test_sample.Case.test_x.extra', 'sup.tests.test_sample'),
                ('sup.tests.sample.Case.test_one', 'sup.tests.sample'),
                ('sample.test_sample.Case.test_one', 'sample.test_sample'),
                ('test_sample.Case.test_one', 'test_sample.Case.test_one')):
            value = {'mutations': [{'id': 'MUT_A', 'test': test}],
                     'tests': [module_name]}
            self.assertRefused('prepush input row malformed: MUT_A', module.parse_input,
                               json.dumps(value))

    def test_input_row_test_must_be_string(self):
        value = {'mutations': [{'id': 'MUT_A', 'test': 5}],
                 'tests': ['sup.tests.test_sample']}
        self.assertRefused('prepush input malformed', module.parse_input, json.dumps(value))

    def test_result_shape_refused(self):
        for text in ('wrong\n-- | ------\nMUT_A | killed',
                     'id | result\nXX\nMUT_A | killed',
                     'id | result\n-- | ------\nMUT_A | killed\nMUT_A | killed',
                     'id | result\n-- | ------\nMUT_A'):
            self.assertRefused('prepush result malformed', module.parse_result, text)

    def test_result_split_preserves_delimiters_in_verdict(self):
        self.assertEqual(module.parse_result(
            'id | result\n-- | ------\nMUT_A | killed | detail\n'),
            {'MUT_A': 'killed | detail'})

    def test_bind_ids_differ(self):
        for tests in ({'MUT_B': 'X.test_one'}, {'MUT_A': 'X.test_one', 'MUT_B': 'X.test_one'}):
            self.assertRefused('prepush table and input ids differ', module.bind,
                               {'MUT_A': ['test_one']}, tests, {'MUT_A': 'killed'})

    def test_bind_test_not_named(self):
        self.assertRefused('prepush test not named in table: MUT_A', module.bind,
                           {'MUT_A': ['test_other']},
                           {'MUT_A': 'X.test_one'}, {'MUT_A': 'killed'})

    def test_bind_result_ids_differ(self):
        self.assertRefused('prepush result ids differ', module.bind,
                           {'MUT_A': ['test_one']}, {'MUT_A': 'X.test_one'}, {})

    def test_bind_rejects_extra_result_ids(self):
        self.assertRefused('prepush result ids differ', module.bind,
                           {'MUT_A': ['test_one']}, {'MUT_A': 'X.test_one'},
                           {'MUT_A': 'killed', 'MUT_Z': 'killed'})

    def test_bind_verdicts_refused(self):
        for verdict in ('SURVIVED', 'killed-by-timeout', 'apply-error', 'no-result',
                        'load-error', 'test-error', 'unrelated-failure'):
            self.assertRefused('prepush mutations not killed: MUT_A=' + verdict, module.bind,
                               {'MUT_A': ['test_one']}, {'MUT_A': 'X.test_one'},
                               {'MUT_A': verdict})
        with self.assertRaisesRegex(ValueError, 'MUT_A=SURVIVED, MUT_B=apply-error'):
            module.bind({'MUT_A': ['test_a'], 'MUT_B': ['test_b']},
                        {'MUT_A': 'X.test_a', 'MUT_B': 'X.test_b'},
                        {'MUT_B': 'apply-error', 'MUT_A': 'SURVIVED'})

    def test_build_receipt_literal(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        self.assertEqual(receipt, {
            'schema': 1, 'base': BASE, 'tree': TREE,
            'table': 'f456e1f71138672d523b4c920cc52e0d4037e399c0a95cf651f2931d2222a7eb',
            'input': __import__('hashlib').sha256(INPUT.encode()).hexdigest(),
            'tests': ['sup.tests.test_sample'],
            'mutations': [
                {'id': 'MUT_A', 'test': 'sup.tests.test_sample.Case.test_one', 'verdict': 'killed'},
                {'id': 'MUT_B', 'test': 'sup.tests.test_sample.Case.test_two', 'verdict': 'killed'}]})

    def test_build_binding_values_refused(self):
        for base, tree, message in (
                ('A' * 40, TREE, 'prepush base malformed'),
                ('a' * 41, TREE, 'prepush base malformed'),
                ('x' * 39, TREE, 'prepush base malformed'),
                (BASE, 'A' * 40, 'prepush tree malformed'),
                (BASE, 'a' * 41, 'prepush tree malformed'),
                (BASE, 'a' * 39, 'prepush tree malformed')):
            self.assertRefused(message, module.build, base, tree, TABLE, INPUT, RESULT)
        self.assertRefused('prepush table and input ids differ', module.build, BASE, TREE,
                           TABLE, INPUT.replace('MUT_B', 'MUT_C'), RESULT)

    def test_build_sorts_unique_test_modules_and_mutations(self):
        value = dict(INPUT_OBJ)
        value['mutations'] = list(reversed(INPUT_OBJ['mutations']))
        value['tests'] = [
            'sup.tests.test_zeta', 'sup.tests.test_sample', 'sup.tests.test_delta',
            'sup.tests.test_beta', 'sup.tests.test_omega', 'sup.tests.test_alpha',
            'sup.tests.test_gamma', 'sup.tests.test_theta', 'sup.tests.test_sample']
        receipt = module.build(BASE, TREE, TABLE, json.dumps(value), RESULT)
        self.assertEqual(receipt['tests'], [
            'sup.tests.test_alpha', 'sup.tests.test_beta', 'sup.tests.test_delta',
            'sup.tests.test_gamma', 'sup.tests.test_omega', 'sup.tests.test_sample',
            'sup.tests.test_theta', 'sup.tests.test_zeta'])
        self.assertEqual(receipt['mutations'], [
            {'id': 'MUT_A', 'test': 'sup.tests.test_sample.Case.test_one', 'verdict': 'killed'},
            {'id': 'MUT_B', 'test': 'sup.tests.test_sample.Case.test_two', 'verdict': 'killed'}])

    def test_verify_accepts_fresh_receipt(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        self.assertTrue(module.verify(json.dumps(receipt), BASE, TREE, TABLE, INPUT))

    def test_verify_stale_each_key(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        for key, value in (('base', '3' * 40), ('tree', '4' * 40), ('table', '0' * 64),
                           ('input', '0' * 64), ('tests', []),
                           ('mutations', list(reversed(receipt['mutations']))), ('schema', 2)):
            altered = dict(receipt)
            altered[key] = value
            self.assertRefused('prepush receipt stale: ' + key, module.verify,
                               json.dumps(altered), BASE, TREE, TABLE, INPUT)

    def test_verify_schema_requires_exact_json_type(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        for schema in (True, 1.0):
            altered = dict(receipt)
            altered['schema'] = schema
            self.assertRefused('prepush receipt stale: schema', module.verify,
                               json.dumps(altered), BASE, TREE, TABLE, INPUT)

    def test_verify_mutations_shape_refused(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        for rows in ('x', 5):
            altered = dict(receipt)
            altered['mutations'] = rows
            self.assertRefused('prepush result ids differ', module.verify,
                               json.dumps(altered), BASE, TREE, TABLE, INPUT)

    def test_verify_receipt_shape_refused(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        self.assertRefused('prepush receipt malformed', module.verify, '{',
                           BASE, TREE, TABLE, INPUT)
        altered = dict(receipt)
        altered['extra'] = True
        self.assertRefused('prepush receipt malformed', module.verify,
                           json.dumps(altered), BASE, TREE, TABLE, INPUT)
        self.assertRefused('prepush receipt malformed', module.verify,
                           json.dumps({key: receipt[key] for key in reversed(module.KEYS)}),
                           BASE, TREE, TABLE, INPUT)
        altered = dict(receipt)
        altered['mutations'] = [None]
        self.assertRefused('prepush result ids differ', module.verify,
                           json.dumps(altered), BASE, TREE, TABLE, INPUT)

    def test_verify_not_killed_refused(self):
        receipt = module.build(BASE, TREE, TABLE, INPUT, RESULT)
        receipt['mutations'][0]['verdict'] = 'SURVIVED'
        self.assertRefused('prepush mutations not killed: MUT_A=SURVIVED', module.verify,
                           json.dumps(receipt), BASE, TREE, TABLE, INPUT)

    def test_cli_build_and_verify(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, value in (('table', TABLE), ('input', INPUT), ('result', RESULT)):
                paths[name] = Path(folder) / name
                paths[name].write_text(value)
            common = [sys.executable, '-I', '-B', str(MODULE_PATH)]
            built = subprocess.run(common + ['build', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--result', str(paths['result'])], capture_output=True, text=True,
                env={key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}, timeout=20)
            self.assertEqual((built.returncode, built.stderr), (0, ''))
            receipt = Path(folder) / 'receipt'
            receipt.write_text(built.stdout)
            verified = subprocess.run(common + ['verify', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--receipt', str(receipt)], capture_output=True, text=True,
                env={key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}, timeout=20)
            self.assertEqual((verified.returncode, verified.stdout.strip()), (0, 'ok'))
            paths['result'].write_text('id | result\n-- | ------\nMUT_A | SURVIVED\nMUT_B | killed\n')
            refused = subprocess.run(common + ['build', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--result', str(paths['result'])], capture_output=True, text=True,
                env={key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}, timeout=20)
            self.assertEqual((refused.returncode, refused.stdout, refused.stderr),
                             (2, '', 'prepush mutations not killed: MUT_A=SURVIVED\n'))

    def test_module_helper_search_path_is_prepended(self):
        self.assertEqual(module._ROOT, ROOT)
        self.assertEqual(sys.path[0], str(module._ROOT / 'sup'))

    def test_cli_flags_required(self):
        command = [sys.executable, '-I', '-B', str(MODULE_PATH)]
        for verb, expected in (('build', 'error: prepush build needs --result'),
                               ('verify', 'error: prepush verify needs --receipt')):
            result = subprocess.run(command + [verb, '--base', BASE, '--tree', TREE,
                '--table', 'x', '--input', 'y'], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr.splitlines()[-1], expected)

    def test_cli_requires_subcommand_and_input_flags(self):
        command = [sys.executable, '-I', '-B', str(MODULE_PATH)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.splitlines()[-1],
                         'error: the following arguments are required: command')
        flags = ('--base', '--tree', '--table', '--input')
        values = {'--base': BASE, '--tree': TREE, '--table': 'x', '--input': 'y'}
        for verb in ('build', 'verify'):
            for missing in flags:
                args = [part for flag, value in values.items() if flag != missing
                        for part in (flag, value)]
                result = subprocess.run(command + [verb] + args, capture_output=True,
                                        text=True, timeout=20)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.splitlines()[-1],
                                 'prepush_evidence.py ' + verb + ': error: the following arguments '
                                 'are required: ' + missing)

    def test_cli_oversized_result_and_receipt_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, value in (('table', TABLE), ('input', INPUT)):
                paths[name] = Path(folder) / name
                paths[name].write_text(value)
            command = [sys.executable, '-I', '-B', str(MODULE_PATH)]
            oversized = Path(folder) / 'oversized'
            oversized.write_bytes(b'x' * (module.LIMITS['result'] + 1))
            build = subprocess.run(command + ['build', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--result', str(oversized)], capture_output=True, text=True, timeout=20)
            self.assertEqual((build.returncode, build.stdout, build.stderr),
                             (2, '', 'prepush result too large\n'))
            oversized.write_bytes(b'x' * (module.LIMITS['receipt'] + 1))
            verify = subprocess.run(command + ['verify', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--receipt', str(oversized)], capture_output=True, text=True, timeout=20)
            self.assertEqual((verify.returncode, verify.stdout, verify.stderr),
                             (2, '', 'prepush receipt too large\n'))


if __name__ == '__main__':
    unittest.main()
