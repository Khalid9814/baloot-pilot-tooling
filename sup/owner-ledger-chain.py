#!/usr/bin/env python3
"""Hash-chain verbatim supervisor OWNER records; this is evidence, not access control.

TSV columns: row, ledger_lines (1-based inclusive), block_sha256, chain_sha256,
block_json. JSON preserves exact multiline text on one TSV row. Formula:
sha256(previous lowercase hex + block without its final newline), initially ''.
The fixed v53 seed is checked before either verification or extension. Verification
also compares every row with the current ledger inventory and names every omission.
Post-seed rows use append order; blocks retain exact ledger line spans.
Use seed once, then append after recording new owner chat, and echo stdout to the
owner. verify --expected-head accepts a previously echoed full digest as an anchor.
No command records an owner answer or grants any approval.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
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
import subprocess
import sys
import tempfile

TASKS = Path('/home/khalid/work/codex-tasks')
SEED_HEAD = '0a544b9fbec896de6629e9ac593b6037fa060ac53f6282ed942142c97f4a3e06'
COLUMNS = ['row', 'ledger_lines', 'block_sha256', 'chain_sha256', 'block_json']
ORIGIN_COLUMNS = COLUMNS + ['origin']
TAB = '\t'
NEWLINE = '\n'
STAMP = r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z'
OWNER = re.compile(r'- (' + STAMP + r') OWNER (?:chat(?:\s|$)|\(chat, verbatim\) )')
OWNER_CANDIDATE = re.compile(r'^\s*(?:-\s+)?(?:\S+\s+)?OWNER\s+(?:chat\b|\(chat,\s*verbatim\))')


class Refused(ValueError):
    pass


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def seed_plan(text):
    """Recover seed definitions from the chain, pinned to the fixed v53 anchor.

    The chain supplies ranges, never a new trust root. inventory() checks the
    exact ledger bytes and all fourteen hashes against SEED_HEAD afterwards.
    """
    rows=decode(text)
    if len(rows)<14 or rows[13][3]!=SEED_HEAD:
        raise Refused('chain seed differs from fixed v53 anchor')
    return dict(execution_policy=dict(owner_answers_chain_seed=[
        dict(ledger_lines=r[1],block_sha256=r[2],chain_sha256=r[3]) for r in rows[:14]]))


def inventory(ledger, plan):
    """Extract exact seed bytes, then complete class (a)/(b) records in ledger order."""
    seeds = plan['execution_policy']['owner_answers_chain_seed']
    if not isinstance(seeds, list) or len(seeds) != 14:
        raise Refused('expected the 14 v53 seed definitions')
    lines = ledger.split('\n')
    blocks, previous_end, covered = [], 0, set()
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
        covered.update(range(start, end + 1))
        previous_end = end
    rows = chain_rows(blocks)
    if rows[-1][3] != SEED_HEAD or any(r[3] != s['chain_sha256'] for r, s in zip(rows, seeds)):
        raise Refused('seed differs from the owner-approved v53 anchor')
    # Representation: exact header plus every continuation line up to the next
    # top-level ledger entry (or EOF), excluding trailing blank separators. It
    # deliberately does not parse questions or infer approval from this evidence.
    i = 0
    while i < len(lines):
        if i + 1 in covered:
            i += 1
            continue
        line = lines[i]
        if not OWNER_CANDIDATE.match(line):
            i += 1
            continue
        match = OWNER.match(line)
        try:
            if not match:
                raise ValueError('malformed OWNER header')
            datetime.strptime(match[1], '%Y-%m-%dT%H:%M:%SZ')
        except ValueError as error:
            raise Refused(f'ledger line {i + 1}: {error}') from error
        end = i + 1
        while end < len(lines) and not lines[end].startswith('- '):
            end += 1
        trimmed = end
        while trimmed > i + 1 and not lines[trimmed - 1].strip():
            trimmed -= 1
        blocks.append((f'{i + 1}-{trimmed}', '\n'.join(lines[i:trimmed])))
        i = end

    return chain_rows(blocks)


def chain_rows(blocks):
    rows, previous = [], ''
    for number, item in enumerate(blocks, 1):
        span, block = item[:2]
        origin = item[2] if len(item) == 3 else None
        block_digest = digest(block)
        if origin is None:
            previous = digest(previous + block)
            row = [str(number), span, block_digest, previous, json.dumps(block, ensure_ascii=False)]
        else:
            if origin not in ('central', 'worker'):
                raise Refused('invalid owner chain row')
            previous = hashlib.sha256(previous.encode('ascii') + block.encode('utf-8') +
                                      b'\0' + origin.encode('ascii')).hexdigest()
            row = [str(number), span, block_digest, previous, json.dumps(block, ensure_ascii=False), origin]
        rows.append(row)
    return rows


def encode(rows):
    out = io.StringIO(newline='')
    writer = csv.writer(out, delimiter=TAB, lineterminator=NEWLINE)
    writer.writerow(ORIGIN_COLUMNS if any(len(row) == 6 for row in rows) else COLUMNS)
    writer.writerows(rows)
    return out.getvalue()


def decode(text):
    try:
        parsed = list(csv.reader(io.StringIO(text, newline=''), delimiter=TAB, strict=True))
    except csv.Error as error:
        raise Refused('malformed owner chain TSV') from error
    if not parsed or parsed[0] not in (COLUMNS, ORIGIN_COLUMNS) or len(parsed) == 1:
        raise Refused('missing chain rows or invalid TSV header')
    six_header = parsed[0] == ORIGIN_COLUMNS
    rows = parsed[1:]
    previous = ''
    for number, row in enumerate(rows, 1):
        if len(row) not in (5, 6) or (not six_header and len(row) != 5) or row[0] != str(number):
            raise Refused('missing, reordered or malformed chain row')
        origin = row_origin(row)
        try:
            block = json.loads(row[4])
        except (json.JSONDecodeError, TypeError) as error:
            raise Refused('malformed owner chain block JSON') from error
        if not isinstance(block, str) or block.endswith('\n') or not OWNER.match(block):
            raise Refused('row is not an exact OWNER chat block')
        if origin == 'legacy':
            previous = digest(previous + block)
        else:
            previous = hashlib.sha256(previous.encode('ascii') + block.encode('utf-8') +
                                      b'\0' + origin.encode('ascii')).hexdigest()
        if row[2] != digest(block) or row[3] != previous:
            raise Refused('broken chain at row ' + str(number))
    return rows


def row_origin(row):
    if not isinstance(row, (list, tuple)):
        raise Refused('invalid owner chain row')
    if len(row) == 5:
        return 'legacy'
    if len(row) == 6 and row[5] in ('central', 'worker'):
        return row[5]
    raise Refused('invalid owner chain row')


def verify(text, expected, allow_prefix=False, expected_head=None):
    rows = decode(text)
    if len(rows) < 14 or rows[:14] != expected[:14]:
        raise Refused('missing or altered fixed seed rows')
    # Extension order is append order. This preserves previously echoed heads
    # when an explicitly identified historical omission is added later.
    known = {r[1]: r for r in expected}
    seen = set()
    for row in rows:
        reference = known.get(row[1])
        same_block = (reference is not None and row[1] == reference[1] and
                      row[2] == reference[2] and row[4] == reference[4])
        if row[1] in seen or not same_block:
            raise Refused('chain differs from verbatim ledger block at lines ' + row[1])
        seen.add(row[1])
    missing = [r[1] for r in expected if r[1] not in seen]
    if missing and not allow_prefix:
        raise Refused('unchained OWNER chat ledger lines: ' + ', '.join(missing))
    if expected_head is not None and (not re.fullmatch('[0-9a-f]{64}',expected_head) or
                                     expected_head not in {r[3] for r in rows}):
        raise Refused('chain does not extend the latest echoed digest')
    return rows[-1][3]


def checkpoint_path(chain):
    return Path(os.environ.get('OWNER_CHAIN_CHECKPOINT',str(chain)+'.checkpoint.json'))


def checkpoint_head(path,read=None):
    """Read the supervisor's durable echo acknowledgement, never infer freshness."""
    path=Path(path)
    if read is None:
        if path.is_symlink():raise Refused('symlinked echoed checkpoint')
        if not path.is_file():raise Refused('regular echoed checkpoint file required')
    data=json.loads(read(path) if read is not None else path.read_bytes())
    if (not isinstance(data,dict) or set(data)!={'head','echo_reference','recorded_at'} or
        not isinstance(data['head'],str) or not re.fullmatch('[0-9a-f]{64}',data['head']) or
        not isinstance(data['echo_reference'],str) or not data['echo_reference'].strip() or
        not isinstance(data['recorded_at'],str)):
        raise Refused('invalid echoed checkpoint receipt')
    datetime.strptime(data['recorded_at'],'%Y-%m-%dT%H:%M:%SZ')
    return data['head']


def record_checkpoint(path,head,reference):
    """Explicit supervisor acknowledgement AFTER echoing head in the cited chat.

    Neither recording an answer nor scheduling a notification calls this API.
    The reference identifies the completed supervisor echo; no signing is added.
    """
    if not reference or not reference.strip():raise Refused('completed supervisor echo reference required')
    path=Path(path)
    fd,tmp=tempfile.mkstemp(prefix='.echo-checkpoint-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(dict(head=head,echo_reference=reference,
                recorded_at=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')),f)
            f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def install(path, text):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup_root = Path('/tmp/sol-bak-' + stamp)
    backup = backup_root / path.resolve().relative_to('/')
    backup.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, backup)
    else:
        backup.with_name(backup.name + '.absent').touch()
    with tempfile.TemporaryDirectory(prefix='sol-chain-') as directory:
        old, new = Path(directory) / 'old', Path(directory) / 'new'
        new.write_text(text, encoding='utf-8')
        safe = Path(__file__).with_name('safe-edit.py')
        if path.exists():
            old.write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
            args = [str(safe), str(path), str(old), str(new)]
        else:
            args = [str(safe), '--create', str(path), str(new)]
        subprocess.run([sys.executable, *args], check=True, stdout=subprocess.DEVNULL)
    shutil.rmtree(backup_root)  # only this successful operation's backup


def append_one(text, expected, line, timestamp, expected_head=None, origin=None):
    verify(text, expected, allow_prefix=True, expected_head=expected_head)
    rows = decode(text)
    if expected_head is not None and rows[-1][3]!=expected_head:
        raise Refused('append head changed since recorder checkpoint')
    chosen = next((r for r in expected if r[1].split('-')[0] == str(line)), None)
    if chosen is None:
        raise Refused('no OWNER block starting at ledger line ' + str(line))
    block = json.loads(chosen[4])
    if OWNER.match(block)[1] != timestamp:
        raise Refused('timestamp differs at ledger line ' + str(line))
    if chosen[1] in {r[1] for r in rows}:
        raise Refused('OWNER block already chained at ledger lines ' + chosen[1])
    if origin not in (None, 'central', 'worker'):
        raise Refused('invalid owner chain row')
    block_json = json.dumps(block, ensure_ascii=False)
    block_digest = digest(block)
    previous = rows[-1][3]
    if origin is None:
        head = digest(previous + block)
        appended = [str(len(rows) + 1), chosen[1], block_digest, head, block_json]
    else:
        head = hashlib.sha256(previous.encode('ascii') + block.encode('utf-8') +
                              b'\0' + origin.encode('ascii')).hexdigest()
        appended = [str(len(rows) + 1), chosen[1], block_digest, head, block_json, origin]
    return [list(r) for r in rows] + [appended]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['seed', 'append', 'verify','checkpoint'])
    parser.add_argument('--ledger', type=Path, default=Path(os.environ.get('LEDGER',TASKS / 'claude-ledger.md')))
    parser.add_argument('--plan', type=Path, default=Path(os.environ.get('OWNER_CHAIN_PLAN',TASKS / 'master-plan-v53.json')))
    parser.add_argument('--chain', type=Path, default=Path(os.environ.get('OWNER_CHAIN',TASKS / 'owner-answers.chain.tsv')))
    parser.add_argument('--checkpoint',type=Path,help='require proof of extension from this durable echoed receipt')
    parser.add_argument('--echo-reference',help='completed supervisor chat echo reference (checkpoint only)')
    parser.add_argument('--expected-head')
    parser.add_argument('--block', help='verify requires this exact verbatim block in one chain row')
    parser.add_argument('--line', type=int, help='exact 1-based OWNER block header line (append only)')
    parser.add_argument('--timestamp', help='exact UTC timestamp on that header (append only)')
    args = parser.parse_args(argv)
    try:
        # A directory flock avoids creating a runtime lock file during read-only
        # verification, and serializes this tool's writers across atomic replaces.
        fd = os.open(args.chain.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if args.command != 'verify' else fcntl.LOCK_SH)
            ledger = args.ledger.read_bytes()
            expected = inventory(ledger.decode('utf-8'), json.loads(args.plan.read_text(encoding='utf-8')))
            if args.command in ('verify','checkpoint'):
                text = args.chain.read_text(encoding='utf-8')
                head = verify(text, expected, expected_head=args.expected_head)
                checkpoint=args.checkpoint or checkpoint_path(args.chain)
                if args.checkpoint is not None or args.command=='checkpoint':
                    if checkpoint.exists() or args.command=='verify':
                        verify(text,expected,expected_head=checkpoint_head(checkpoint))
                if args.command=='checkpoint':
                    if not args.expected_head or args.expected_head!=head:
                        raise Refused('checkpoint must acknowledge the exact current head')
                    record_checkpoint(checkpoint,head,args.echo_reference)
                if args.block is not None and sum(json.loads(r[4]) == args.block for r in decode(text)) != 1:
                    raise Refused('exact approval block missing or ambiguous in verified chain')
            else:
                if args.command == 'seed' and args.chain.exists():
                    raise Refused('seed never overwrites an existing chain; use append')
                if args.command == 'append':
                    if not args.line or not args.timestamp or not args.expected_head:
                        raise Refused('append requires --line, --timestamp and --expected-head; never absorbs other owner lines')
                    selected = append_one(args.chain.read_text(encoding='utf-8'), expected,
                                          args.line, args.timestamp, args.expected_head)
                else:
                    selected = expected[:14]  # seed never absorbs post-seed OWNER lines
                if args.ledger.read_bytes() != ledger:
                    raise Refused('ledger changed during the operation')
                install(args.chain, encode(selected))
                head = verify(args.chain.read_text(encoding='utf-8'), expected, allow_prefix=True)
            print(head)
            print(f'OWNER chain: {len(decode(args.chain.read_text()))}/{len(expected)} blocks; seed[14]={SEED_HEAD}', file=sys.stderr)
        finally:
            os.close(fd)
        return 0
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, csv.Error) as exc:
        print('OWNER chain refused: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
