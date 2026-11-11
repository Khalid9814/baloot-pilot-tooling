#!/usr/bin/env python3
"""Hash-chain verbatim supervisor OWNER records; this is evidence, not access control.

TSV columns: row, ledger_lines (1-based inclusive), block_sha256, chain_sha256,
block_json. JSON preserves exact multiline text on one TSV row. Formula:
sha256(previous lowercase hex + block without its final newline), initially ''.
The fixed v53 seed is checked before either verification or extension. Verification
also compares every row with the current ledger inventory, detecting a lost tail.
Use seed once, then append after recording new owner chat, and echo stdout to the
owner. verify --expected-head accepts a previously echoed full digest as an anchor.
No command records an owner answer or grants any approval.
"""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

TASKS = Path('/home/khalid/work/codex-tasks')
SEED_HEAD = '0a544b9fbec896de6629e9ac593b6037fa060ac53f6282ed942142c97f4a3e06'
COLUMNS = ['row', 'ledger_lines', 'block_sha256', 'chain_sha256', 'block_json']
STAMP = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z'
OWNER = re.compile(r'- (' + STAMP + r') OWNER (?:chat(?:\s|$)|\(chat, verbatim\) )')
QA = re.compile(r'Question(?: \([^\n]+?\))?: «[^«»]+»[ .]* Answer verbatim: «[^«»]+»', re.S)


class Refused(ValueError):
    pass


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def inventory(ledger, plan):
    """Extract exact seed bytes, then complete class (a)/(b) records in ledger order."""
    seeds = plan['execution_policy']['owner_answers_chain_seed']
    if not isinstance(seeds, list) or len(seeds) != 14:
        raise Refused('expected the 14 v53 seed definitions')
    lines = ledger.split('\n')
    blocks, previous_end = [], 0
    for seed in seeds:
        match = re.fullmatch(r'([1-9][0-9]*)-([1-9][0-9]*)', seed['ledger_lines'])
        if not match:
            raise Refused('invalid seed range')
        start, end = map(int, match.groups())
        if start <= previous_end or end < start or end > len(lines):
            raise Refused('seed range missing or out of order')
        block = '\n'.join(lines[start - 1:end])
        header = OWNER.match(block)
        if not header:
            raise Refused('seed is not an anchored OWNER chat block')
        datetime.strptime(header[1], '%Y-%m-%dT%H:%M:%SZ')
        if digest(block) != seed['block_sha256']:
            raise Refused('seed block digest mismatch: ' + seed['ledger_lines'])
        blocks.append((seed['ledger_lines'], block))
        previous_end = end
    rows = chain_rows(blocks)
    if rows[-1][3] != SEED_HEAD or any(r[3] != s['chain_sha256'] for r, s in zip(rows, seeds)):
        raise Refused('seed differs from the owner-approved v53 anchor')
    # The seed deliberately includes the historical (20a) non-answer without a
    # question. Later incomplete records remain context and can authorize nothing.
    for i in range(previous_end, len(lines)):
        line = lines[i]
        match = OWNER.match(line)
        if not match or not QA.search(line):
            continue
        datetime.strptime(match[1], '%Y-%m-%dT%H:%M:%SZ')
        blocks.append((f'{i + 1}-{i + 1}', line))
    return chain_rows(blocks)


def chain_rows(blocks):
    rows, previous = [], ''
    for number, (span, block) in enumerate(blocks, 1):
        previous = digest(previous + block)
        rows.append([str(number), span, digest(block), previous, json.dumps(block, ensure_ascii=False)])
    return rows


def encode(rows):
    out = io.StringIO(newline='')
    writer = csv.writer(out, delimiter='\t', lineterminator='\n')
    writer.writerow(COLUMNS)
    writer.writerows(rows)
    return out.getvalue()


def decode(text):
    parsed = list(csv.reader(io.StringIO(text, newline=''), delimiter='\t', strict=True))
    if not parsed or parsed[0] != COLUMNS or len(parsed) == 1:
        raise Refused('missing chain rows or invalid TSV header')
    rows = parsed[1:]
    previous = ''
    for number, row in enumerate(rows, 1):
        if len(row) != len(COLUMNS) or row[0] != str(number):
            raise Refused('missing, reordered or malformed chain row')
        block = json.loads(row[4])
        if not isinstance(block, str) or block.endswith('\n') or not OWNER.match(block):
            raise Refused('row is not an exact OWNER chat block')
        previous = digest(previous + block)
        if row[2] != digest(block) or row[3] != previous:
            raise Refused('broken chain at row ' + str(number))
    return rows


def verify(text, expected, allow_prefix=False, expected_head=None):
    rows = decode(text)
    if len(rows) < 14 or len(rows) > len(expected) or (not allow_prefix and len(rows) != len(expected)):
        raise Refused('missing or extra ledger chain row')
    if rows != expected[:len(rows)]:
        raise Refused('chain rows differ from the verbatim OWNER ledger inventory')
    if expected_head is not None and rows[-1][3] != expected_head:
        raise Refused('chain head differs from the echoed digest')
    return rows[-1][3]


def install(path, text):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = Path('/tmp/sol-bak-' + stamp) / path.resolve().relative_to('/')
    backup.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, backup)
    else:
        backup.with_name(backup.name + '.absent').touch()
    fd, tmp = tempfile.mkstemp(prefix='.owner-chain-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['seed', 'append', 'verify'])
    parser.add_argument('--ledger', type=Path, default=TASKS / 'claude-ledger.md')
    parser.add_argument('--plan', type=Path, default=TASKS / 'master-plan-v53.json')
    parser.add_argument('--chain', type=Path, default=TASKS / 'owner-answers.chain.tsv')
    parser.add_argument('--expected-head')
    args = parser.parse_args(argv)
    try:
        # A directory flock avoids creating a runtime lock file during read-only
        # verification, and serializes this tool's writers across atomic replaces.
        fd = os.open(args.chain.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if args.command != 'verify' else fcntl.LOCK_SH)
            ledger = args.ledger.read_bytes()
            expected = inventory(ledger.decode('utf-8'), json.loads(args.plan.read_text(encoding='utf-8')))
            if args.command == 'verify':
                head = verify(args.chain.read_text(encoding='utf-8'), expected, expected_head=args.expected_head)
            else:
                if args.command == 'seed' and args.chain.exists():
                    raise Refused('seed never overwrites an existing chain; use append')
                if args.command == 'append':
                    verify(args.chain.read_text(encoding='utf-8'), expected, allow_prefix=True, expected_head=args.expected_head)
                if args.ledger.read_bytes() != ledger:
                    raise Refused('ledger changed during the operation')
                install(args.chain, encode(expected))
                head = verify(args.chain.read_text(encoding='utf-8'), expected)
            print(head)
            print(f'OWNER chain verified: {len(expected)} rows; seed[14]={SEED_HEAD}', file=sys.stderr)
        finally:
            os.close(fd)
        return 0
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, csv.Error) as exc:
        print('OWNER chain refused: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
