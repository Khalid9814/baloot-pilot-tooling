"""Build receipts that round-trip through the bounded verifier."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / 'sup' / 'engine' / 'prepush_evidence.py'
spec = importlib.util.spec_from_file_location('prepush_receipt_output', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

BASE = '1' * 40
TREE = '2' * 40


def runner_row(ident):
    return {'id': ident, 'path': 'sup/engine/prepush_evidence.py',
            'old': 'old', 'new': 'new',
            'test': 'sup.tests.test_sample.Case.test_one'}


def run_cli(folder, *args):
    home = Path(folder) / 'home'
    home.mkdir(exist_ok=True)
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PYTHONHASHSEED': '0',
           'LC_ALL': 'C.UTF-8'}
    command = [sys.executable, '-I', '-B', str(MODULE_PATH), *args]
    return subprocess.run(command, capture_output=True, text=True, env=env, timeout=20)


def receipt_boundary_inputs():
    mutations = []
    table_rows = ['| Mutation | Named killing test |', '|---|---|']
    result_rows = ['id | result', '-- | ------']
    for index in range(600):
        ident = 'M' + str(index).zfill(4)
        mutations.append(runner_row(ident))
        table_rows.append('| ' + ident + ' | test_one |')
        result_rows.append(ident + ' | killed')
    input_value = {'mutations': mutations, 'tests': ['sup.tests.test_sample']}
    table_text = '\n'.join(table_rows)
    result_text = '\n'.join(result_rows)
    initial = module.build(BASE, TREE, table_text, json.dumps(input_value), result_text)
    initial_size = len(json.dumps(initial, separators=(',', ':')).encode('utf-8'))
    padding = module.LIMITS['receipt'] - initial_size
    input_value['mutations'][-1]['test'] = (
        'sup.tests.test_sample.' + 'C' + 'x' * (padding + 3) + '.test_one')
    input_text = json.dumps(input_value)
    return table_text, input_text, result_text


class PrepushReceiptOutput(unittest.TestCase):
    def test_cli_build_receipt_at_limit_verifies(self):
        table_text, input_text, result_text = receipt_boundary_inputs()
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, value in (('table', table_text), ('input', input_text),
                                ('result', result_text)):
                paths[name] = Path(folder) / name
                paths[name].write_text(value)
            built = run_cli(
                folder, 'build', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--result', str(paths['result']))
            self.assertEqual((built.returncode, built.stderr), (0, ''))
            self.assertEqual(len(built.stdout.encode('utf-8')), 65536)
            receipt = Path(folder) / 'receipt'
            receipt.write_text(built.stdout)
            verified = run_cli(
                folder, 'verify', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--receipt', str(receipt))
            self.assertEqual((verified.returncode, verified.stdout, verified.stderr),
                             (0, 'ok\n', ''))

    def test_cli_build_1000_mutations_refuses_oversized_receipt(self):
        mutations = []
        table_rows = ['| Mutation | Named killing test |', '|---|---|']
        result_rows = ['id | result', '-- | ------']
        for index in range(1000):
            ident = 'M' + str(index).zfill(4)
            mutations.append(runner_row(ident))
            table_rows.append('| ' + ident + ' | test_one |')
            result_rows.append(ident + ' | killed')
        input_text = json.dumps({
            'mutations': mutations, 'tests': ['sup.tests.test_sample']})
        table_text = '\n'.join(table_rows)
        result_text = '\n'.join(result_rows)
        with tempfile.TemporaryDirectory() as folder:
            paths = {}
            for name, value in (('table', table_text), ('input', input_text),
                                ('result', result_text)):
                paths[name] = Path(folder) / name
                paths[name].write_text(value)
            built = run_cli(
                folder, 'build', '--base', BASE, '--tree', TREE,
                '--table', str(paths['table']), '--input', str(paths['input']),
                '--result', str(paths['result']))
        self.assertEqual((built.returncode, built.stdout, built.stderr),
                         (2, '', 'prepush receipt too large\n'))


if __name__ == '__main__':
    unittest.main()
