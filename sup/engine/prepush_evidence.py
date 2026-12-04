"""Build and verify mutation evidence bound to the mutation runner's input.

Evidence requires the runner's optional per-mutation test selector. Receipts
hash the exact runner input bytes; they do not prove the runner applied each
mutation.
"""
# LIBRARY_ADMISSION: Load trusted helpers by path | importlib.util |
#   importlib.util.spec_from_file_location, module_from_spec, spec.loader.exec_module |
#   Python 3.12 importlib.util docs, checked 2026-12-01 | sup/engine/prepush_evidence.py
# LIBRARY_ADMISSION: Build table parser | repo:sup/engine/tooling_testgate.py |
#   _markdown_with_raw_cell_counts(), _table_rows(tokens, start) |
#   tooling_testgate.py documented API, checked 2026-12-01 | sup/engine/prepush_evidence.py
# LIBRARY_ADMISSION: Bounded read and digest | repo:sup/isolation_policy.py |
#   bounded_leaf(path, limit, kind), digest(value) |
#   isolation_policy.py documented API, checked 2026-12-01 | sup/engine/prepush_evidence.py
import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

LIMITS = {'table': 262144, 'input': 1048576, 'result': 65536, 'receipt': 65536}
KEYS = ('schema', 'base', 'tree', 'table', 'input', 'tests', 'mutations')
_ENGINE = Path(__file__).resolve().parent
_ROOT = _ENGINE.parents[1]
sys.path.insert(0, str(_ROOT / 'sup'))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_gate = _load('prepush_tooling_testgate', _ENGINE / 'tooling_testgate.py')
_policy = _load('prepush_isolation_policy', _ROOT / 'sup' / 'isolation_policy.py')


def read_text(path, kind):
    try:
        raw = _policy.bounded_leaf(path, LIMITS[kind], 'prepush ' + kind)
    except KeyError as exc:
        raise ValueError('prepush kind malformed') from exc
    if raw is None:
        raise ValueError('prepush ' + kind + ' absent')
    try:
        return raw.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise ValueError('prepush ' + kind + ' is not utf-8') from exc


def load_json(text, kind):
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValueError('prepush ' + kind + ' malformed') from exc
    if not isinstance(value, dict):
        raise ValueError('prepush ' + kind + ' malformed')
    return value


def parse_table(text, preserve_qualifiers=False):
    tokens = _gate._markdown_with_raw_cell_counts().parse(text)
    found = {}
    cursor = 0
    while cursor < len(tokens):
        if tokens[cursor].type != 'table_open':
            cursor += 1
            continue
        start = cursor
        end = next((index for index in range(start + 1, len(tokens))
                    if tokens[index].type == 'table_close'), len(tokens))
        rows, headers, _ = _gate._table_rows(tokens, start + 1)
        header = [cell.strip().lower() for cell in rows[0]] if rows else []
        id_cols = [index for index, cell in enumerate(header) if cell in ('mutation', 'id')]
        test_cols = [index for index, cell in enumerate(header)
                     if cell in ('named killing test', 'killing test')]
        meta = tokens[start].meta.get('raw_cell_counts', [])
        if id_cols or test_cols:
            if len(id_cols) != 1 or len(test_cols) != 1:
                raise ValueError('prepush table missing')
            if len(rows) < 2 or len(meta) != len(rows) or any(count != len(header) for count in meta):
                raise ValueError('prepush table malformed rows')
            for row in rows[1:]:
                id_text = row[id_cols[0]].split(':', 1)[0]
                ids = [item.strip() for item in id_text.split('/')]
                names = [item.strip().replace('`', '')
                         for item in row[test_cols[0]].split(',')]
                if not preserve_qualifiers:
                    names = [item.rsplit('.', 1)[-1] for item in names]
                if not ids or any(not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', item) for item in ids):
                    raise ValueError('prepush table malformed id')
                if not names or any(not re.fullmatch(
                        r'(?:[A-Za-z_][A-Za-z0-9_]*\.)*test[A-Za-z0-9_]*', item)
                        for item in names):
                    raise ValueError('prepush table malformed test')
                for item in ids:
                    if item in found:
                        raise ValueError('prepush table malformed id')
                    found[item] = names
        cursor = end + 1
    if not found:
        raise ValueError('prepush table missing')
    return found


def parse_input(text):
    value = load_json(text, 'input')
    if set(value) != {'mutations', 'tests'}:
        raise ValueError('prepush input malformed')
    mutations = value.get('mutations')
    tests = value.get('tests')
    if not isinstance(mutations, list) or not mutations:
        raise ValueError('prepush input malformed')
    if not isinstance(tests, list) or not tests or any(not isinstance(item, str) for item in tests):
        raise ValueError('prepush input malformed')
    result = {}
    for row in mutations:
        if (not isinstance(row, dict)
                or set(row) != {'id', 'path', 'old', 'new', 'test'}
                or not isinstance(row.get('id'), str)
                or not isinstance(row.get('path'), str)
                or not isinstance(row.get('old'), str)
                or not isinstance(row.get('new'), str)
                or not row['old'] or not row['new']
                or not isinstance(row.get('test'), str)):
            raise ValueError('prepush input malformed')
        ident = row['id']
        test = row['test']
        if not re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', ident) or not re.fullmatch(
                r'sup\.tests\.test_[A-Za-z0-9_]+\.[A-Za-z_][A-Za-z0-9_]*\.test[A-Za-z0-9_]*', test):
            raise ValueError('prepush input row malformed: ' + ident)
        if ident in result or '.'.join(test.split('.')[:3]) not in tests:
            raise ValueError('prepush input row malformed: ' + ident)
        result[ident] = test
    return result, tests


def parse_result(text):
    lines = text.splitlines()
    if len(lines) < 3 or lines[:2] != ['id | result', '-- | ------']:
        raise ValueError('prepush result malformed')
    result = {}
    for line in lines[2:]:
        parts = line.split(' | ', 1)
        if len(parts) != 2 or not parts[0] or not parts[1] or parts[0] in result:
            raise ValueError('prepush result malformed')
        result[parts[0]] = parts[1]
    return result


def bind(expected, tests, verdicts):
    if set(expected) != set(tests):
        raise ValueError('prepush table and input ids differ')
    for ident, test in tests.items():
        method = test.rsplit('.', 1)[-1]
        matches = [name for name in expected[ident]
                   if test == name or ('.' in name and test.endswith('.' + name)) or name == method]
        if not matches:
            raise ValueError('prepush test not named in table: ' + ident)
    if set(tests) != set(verdicts):
        raise ValueError('prepush result ids differ')
    failures = [ident + '=' + verdicts[ident] for ident in sorted(verdicts)
                if verdicts[ident] != 'killed']
    if failures:
        raise ValueError('prepush mutations not killed: ' + ', '.join(failures))


def build(base, tree, table_text, input_text, result_text):
    if not re.fullmatch(r'[0-9a-f]{40}', base):
        raise ValueError('prepush base malformed')
    if not re.fullmatch(r'[0-9a-f]{40}', tree):
        raise ValueError('prepush tree malformed')
    table = parse_table(table_text, preserve_qualifiers=True)
    tests, test_files = parse_input(input_text)
    verdicts = parse_result(result_text)
    bind(table, tests, verdicts)
    table_digest_value = table
    if any('.' not in name for names in table.values() for name in names):
        table_digest_value = parse_table(table_text)
    mutations = [{'id': ident, 'test': tests[ident], 'verdict': verdicts[ident]}
                 for ident in sorted(tests)]
    receipt = {'schema': 1, 'base': base, 'tree': tree,
               'table': _policy.digest(table_digest_value),
               'input': hashlib.sha256(input_text.encode('utf-8')).hexdigest(),
               'tests': sorted(set(test_files)), 'mutations': mutations}
    encoded = json.dumps(receipt, separators=(',', ':')).encode('utf-8')
    if len(encoded) > LIMITS['receipt']:
        raise ValueError('prepush receipt too large')
    return receipt


def verify(receipt_text, base, tree, table_text, input_text):
    receipt = load_json(receipt_text, 'receipt')
    if tuple(receipt) != KEYS:
        raise ValueError('prepush receipt malformed')
    rows = receipt.get('mutations')
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('prepush result ids differ')
    result = {row.get('id'): row.get('verdict') for row in rows}
    rebuilt = build(base, tree, table_text, input_text,
                    'id | result\n-- | ------\n' + ''.join(
                        str(key) + ' | ' + str(value) + '\n' for key, value in result.items()))
    for key in KEYS:
        actual = receipt.get(key)
        expected = rebuilt[key]
        if type(actual) is not type(expected) or actual != expected:
            raise ValueError('prepush receipt stale: ' + key)
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(prog='prepush_evidence.py')
    def missing_flag(message):
        print('error: ' + message, file=sys.stderr)
        raise SystemExit(2)
    parser.error = missing_flag
    subparsers = parser.add_subparsers(dest='command', required=True)
    for command in ('build', 'verify'):
        sub = subparsers.add_parser(command)
        sub.add_argument('--base', required=True)
        sub.add_argument('--tree', required=True)
        sub.add_argument('--table', required=True)
        sub.add_argument('--input', required=True)
        sub.add_argument('--result' if command == 'build' else '--receipt')
    args = parser.parse_args(argv)
    if args.command == 'build' and not args.result:
        parser.error('prepush build needs --result')
    if args.command == 'verify' and not args.receipt:
        parser.error('prepush verify needs --receipt')
    try:
        values = [read_text(args.table, 'table'), read_text(args.input, 'input')]
        if args.command == 'build':
            receipt = build(args.base, args.tree, *values, read_text(args.result, 'result'))
            sys.stdout.write(json.dumps(receipt, separators=(',', ':')))
        else:
            verify(read_text(args.receipt, 'receipt'), args.base, args.tree, *values)
            print('ok')
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
