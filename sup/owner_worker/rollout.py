"""Issue, install and validate the owner rollout receipt."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from decision_inventory import _reject_json_constant, _unique_json_object
from jsonschema import Draft202012Validator
from repair_lifecycle import records
import owner_channel
import owner_record
from plan_owner import CHAIN

CAP = 16384
INVALID = 'owner rollout receipt invalid'
QUESTION = 'Approve P0-45r rollout khalidWorks={first} sknana={second} readers={digest}?'
SCHEMA = {
    'type': 'object',
    'required': ['schema', 'generations', 'chain_head', 'row_count', 'readers',
                 'readers_sha256', 'owner_approval'],
    'additionalProperties': False,
    'properties': {
        'schema': {'const': 1},
        'generations': {
            'type': 'object', 'required': ['khalidWorks', 'sknana'],
            'additionalProperties': False,
            'properties': {
                'khalidWorks': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                'sknana': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
            },
        },
        'chain_head': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'row_count': {'type': 'integer', 'minimum': 1},
        'readers': {
            'type': 'array', 'maxItems': 57, 'uniqueItems': True,
            'items': {'type': 'string', 'maxLength': 160,
                      'pattern': r'^(?!/)(?!.*(?:^|/)\.{1,2}(?:/|$))'
                                 r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*$'},
        },
        'readers_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'owner_approval': {
            'type': 'object', 'required': ['reference', 'block_sha256', 'question_sha256'],
            'additionalProperties': False,
            'properties': {
                'reference': {'type': 'string', 'maxLength': 128},
                'block_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
                'question_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
            },
        },
    },
}


def fail(error=None):
    raise ValueError(INVALID) from error


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def receipt_path(state):
    root = owner_channel.state_root(state)
    if root.is_symlink():
        fail()
    return root / 'owner-rollout-receipt.json'


def validate_schema(value):
    if list(Draft202012Validator(SCHEMA).iter_errors(value)):
        fail()
    if (type(value['schema']) is not int or type(value['row_count']) is not int or
            value['readers'] != sorted(value['readers']) or
            any(len(path.encode('utf-8')) > 160 for path in value['readers'])):
        fail()


def decode_receipt(raw):
    try:
        if not isinstance(raw, bytes) or not raw or raw.startswith(b'\xef\xbb\xbf'):
            fail()
        text = raw.decode('utf-8', errors='strict')
        value = json.loads(text, object_pairs_hook=_unique_json_object,
                           parse_constant=_reject_json_constant)
        validate_schema(value)
        if raw != canonical(value) + b'\n':
            fail()
        return value
    except (UnicodeError, ValueError, TypeError, KeyError, json.JSONDecodeError,
            RecursionError) as error:
        fail(error)


def read_receipt(state, read_file=None):
    path = receipt_path(state)
    try:
        if read_file is None:
            raw = records.read(path, CAP, missing=None)
        else:
            probe = read_file(path, missing=b'')
            raw = None if probe == b'' and read_file(path, missing=None) is None else probe
        if raw is None:
            return None
        if not isinstance(raw, bytes) or not raw or len(raw) > CAP:
            fail()
        return raw
    except (OSError, ValueError, TypeError, RecursionError) as error:
        fail(error)


def reader_set(root):
    expression = (r'owner-ledger-chain|owner_chain_evidence|owner-answers\.chain|'
                  r'OWNER_CHAIN|from plan_owner import|\bCHAIN\b|\bOwner\(')
    root = Path(root)
    pattern = re.compile(expression)
    roots = ('sup', 'companion', 'units')
    found = set()
    candidates = [root / 'gate.sh', root / 'prep.sh']
    for name in roots:
        base = root / name
        if base.is_dir():
            for directory, _, files in os.walk(base):
                candidates.extend(Path(directory) / name for name in files)
    for candidate in candidates:
        relative = candidate.relative_to(root).as_posix()
        if '/tests/' in relative or relative.startswith('sup/tests/'):
            continue
        try:
            text = candidate.read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            continue
        if pattern.search(text):
            found.add(relative)
    return sorted(found)


def _approval_reference(reference):
    match = re.fullmatch(r'ledger:(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)#L([1-9][0-9]*)',
                         reference)
    if not match:
        fail()
    return match


def _approval_row(match, rows):
    line = int(match[2])
    row = next((item for item in rows if int(item[1].split('-')[0]) == line), None)
    if row is None or row[0] != str(rows.index(row) + 1):
        fail()
    return row


def _approval_fields(value, rows, match, verify_hashes=True):
    row = _approval_row(match, rows)
    if CHAIN.row_origin(row) == 'worker':
        fail()
    block = json.loads(row[4])
    if owner_channel.MARKER.search(block) is None:
        fail()
    owner_stamp = CHAIN.OWNER.match(block)
    if owner_stamp is None or owner_stamp[1] != match[1]:
        fail()
    question_match = re.search(r' Question: «(.*)» Answer verbatim: «(.*)»$', block)
    if not question_match:
        fail()
    question = question_match[1]
    expected = QUESTION.format(first=value['generations']['khalidWorks'],
                               second=value['generations']['sknana'],
                               digest=value['readers_sha256'])
    if question != expected or question_match[2] != 'اعتمد':
        fail()
    if verify_hashes and (
            hashlib.sha256(block.encode()).hexdigest() != value['owner_approval']['block_sha256'] or
            hashlib.sha256(question.encode()).hexdigest() != value['owner_approval']['question_sha256']):
        fail()
    return row, block


def _receipt_boundaries(value, rows, approval, local_generation=None):
    count = value['row_count']
    if count != int(approval[0]) or count > len(rows) or rows[count - 1][3] != value['chain_head']:
        fail()
    if local_generation is not None and value['generations']['sknana'] != local_generation:
        fail()


def _inputs(ledger, chain, plan):
    ledger_text = owner_record._snapshot(ledger, owner_record.MAX_LEDGER_BYTES)
    chain_text = owner_record._snapshot(chain, owner_record.MAX_CHAIN_BYTES)
    policy = owner_record._policy(plan, chain_text)
    rows = CHAIN.decode(chain_text)
    expected = CHAIN.inventory(ledger_text, policy)
    CHAIN.verify(chain_text, expected, allow_prefix=True)
    return ledger_text, chain_text, rows, policy


def _approval(value, ledger, chain, plan, state, read_file=None):
    ref = value['owner_approval']['reference']
    match = _approval_reference(ref)
    _, _, rows, _ = _inputs(ledger, chain, plan)
    row, block = _approval_fields(value, rows, match)
    owner_channel.require(block, rows, state, read_file=read_file, selected_span=row[1])
    return rows, row


def validate_receipt(raw, ledger, chain, plan, state, read_file=None, local_generation=None):
    try:
        value = decode_receipt(raw)
        readers = reader_set(Path(__file__).resolve().parents[2])
        if (value['readers'] != readers or
                value['readers_sha256'] != hashlib.sha256(canonical(readers)).hexdigest()):
            fail()
        rows, approval = _approval(value, ledger, chain, plan, state, read_file)
        _receipt_boundaries(value, rows, approval, local_generation)
        return value
    except (OSError, ValueError, TypeError, KeyError, IndexError, json.JSONDecodeError,
            RecursionError) as error:
        fail(error)


def check_append(origin, state, ledger, chain, plan):
    if origin not in ('central', 'worker'):
        return False
    raw = read_receipt(state)
    if raw is None:
        return False
    validate_receipt(raw, ledger, chain, plan, state)
    return True


def _generation(value):
    if not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError('owner rollout generation must be lowercase SHA-256')
    return value


def issue(khalidworks_generation, sknana_generation, approval_reference, ledger, chain,
          plan, state, root=None, read_file=None):
    first = _generation(khalidworks_generation)
    second = _generation(sknana_generation)
    readers = reader_set(root or Path(__file__).resolve().parents[2])
    digest = hashlib.sha256(canonical(readers)).hexdigest()
    match = _approval_reference(approval_reference)
    _, _, rows, _ = _inputs(ledger, chain, plan)
    row, block = _approval_fields({'generations': {'khalidWorks': first, 'sknana': second},
                                   'readers_sha256': digest}, rows, match,
                                  verify_hashes=False)
    question = QUESTION.format(first=first, second=second, digest=digest)
    owner_channel.require(block, rows, state, read_file=read_file, selected_span=row[1])
    receipt = {
        'schema': 1,
        'generations': {'khalidWorks': first, 'sknana': second},
        'chain_head': row[3],
        'row_count': int(row[0]),
        'readers': readers,
        'readers_sha256': digest,
        'owner_approval': {'reference': approval_reference,
                           'block_sha256': hashlib.sha256(block.encode()).hexdigest(),
                           'question_sha256': hashlib.sha256(question.encode()).hexdigest()},
    }
    raw = canonical(receipt) + b'\n'
    if len(raw) > CAP:
        fail()
    destination = receipt_path(state)
    destination.parent.mkdir(parents=True, exist_ok=True)
    owner_record.atomic(destination, raw)
    checked = validate_receipt(records.read(destination, CAP), ledger, chain, plan,
                               state, read_file=read_file)
    if checked != receipt:
        fail()
    return destination, hashlib.sha256(raw).hexdigest()


def install(raw, local_generation, ledger, chain, plan, state, read_file=None):
    validate_receipt(raw, ledger, chain, plan, state, read_file,
                     local_generation=_generation(local_generation))
    destination = receipt_path(state)
    destination.parent.mkdir(parents=True, exist_ok=True)
    owner_record.atomic(destination, raw)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path,
                        default=Path('/home/khalid/work/codex-tasks/claude-ledger.md'))
    parser.add_argument('--chain', type=Path,
                        default=Path('/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    parser.add_argument('--plan', type=Path,
                        default=Path('/home/khalid/work/codex-tasks/master-plan-v53.json'))
    parser.add_argument('--state', type=Path, default=owner_channel.state_root())
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('issue')
    create.add_argument('--khalidworks-generation', required=True)
    create.add_argument('--sknana-generation', required=True)
    create.add_argument('--approval-reference', required=True)
    install_cmd = commands.add_parser('install')
    install_cmd.add_argument('--receipt-file', type=Path, required=True)
    install_cmd.add_argument('--local-generation', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'issue':
            path, digest = issue(args.khalidworks_generation, args.sknana_generation,
                                 args.approval_reference, args.ledger, args.chain,
                                 args.plan, args.state)
            print(f'{path} {digest}')
        else:
            raw = records.read(args.receipt_file, CAP)
            install(raw, args.local_generation, args.ledger, args.chain,
                    args.plan, args.state)
            print(owner_channel.state_root(args.state) / 'owner-rollout-receipt.json')
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        print(INVALID, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
