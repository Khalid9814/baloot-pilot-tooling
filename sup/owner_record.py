"""Shared locked ledger-line + chain append, with a durable recovery journal."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from contextlib import contextmanager
from datetime import datetime, timezone
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile
from repair_lifecycle import records
from plan_owner import CHAIN

MAX_PENDING_BYTES = 256 * 1024
MAX_LEDGER_BYTES = 4 * 1024 * 1024
MAX_CHAIN_BYTES = 4 * 1024 * 1024
MAX_PLAN_BYTES = 16 * 1024 * 1024
_REQUIRED = object()


def _append_origin(pending):
    origin = pending.get('origin')
    if origin == 'central' and not pending.get('receipt_required'):
        return None
    return origin


def _origin_allowed(origin, ledger, chain, plan, state=None):
    from owner_worker.rollout import check_append
    return check_append(origin, state, ledger, chain, plan)


def _snapshot(path, limit, *, missing=_REQUIRED, with_size=False):
    path = Path(path)
    try:
        raw = records.read(path, limit, missing=None if missing is _REQUIRED else missing)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise ValueError('regular bounded repair record required: ' + path.name) from e
        raise
    if raw is None:
        if missing is _REQUIRED:
            raise FileNotFoundError(errno.ENOENT, 'No such file or directory', str(path))
        return (missing, 0) if with_size else missing
    text = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
    return (text, len(raw)) if with_size else text


def _plan(text):
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, RecursionError) as e:
        raise ValueError('owner plan malformed JSON') from e
    refusal = ('owner plan must be an object with execution_policy.owner_answers_chain_seed as a list '
               'of objects containing string ledger_lines, block_sha256, and chain_sha256')
    if not isinstance(value, dict):
        raise ValueError(refusal)
    policy = value.get('execution_policy')
    if not isinstance(policy, dict):
        raise ValueError(refusal)
    seeds = policy.get('owner_answers_chain_seed')
    if not isinstance(seeds, list) or any(
            not isinstance(row, dict) or any(not isinstance(row.get(key), str)
                                             for key in ('ledger_lines', 'block_sha256', 'chain_sha256'))
            for row in seeds):
        raise ValueError(refusal)
    return value


def _policy(plan, chain_text):
    text = _snapshot(plan, MAX_PLAN_BYTES, missing=None)
    return CHAIN.seed_plan(chain_text) if text is None else _plan(text)


def _check_proposed(ledger_text, chain_text, policy, pending, *, addition=None, ledger_bytes=None):
    proposed_ledger = ledger_text if addition is None else ledger_text + addition
    current_bytes = len(ledger_text.encode('utf-8')) if ledger_bytes is None else ledger_bytes
    added_bytes = 0 if addition is None else len(addition.encode('utf-8'))
    if current_bytes + added_bytes > MAX_LEDGER_BYTES:
        raise ValueError('owner ledger would exceed byte limit')
    expected = CHAIN.inventory(proposed_ledger, policy)
    rows = CHAIN.decode(chain_text)
    span = next((r for r in expected if r[1].split('-')[0] == str(pending['line'])), None)
    if span is None or json.loads(span[4]) != pending['block']:
        raise ValueError('owner transaction reserved span differs')
    if any(r[1] == span[1] for r in rows):
        encoded = CHAIN.encode(rows)
    else:
        rows = CHAIN.append_one(chain_text, expected, pending['line'], pending['stamp'],
                                expected_head=pending['head'], origin=_append_origin(pending))
        encoded = CHAIN.encode(rows)
    if len(encoded.encode('utf-8')) > MAX_CHAIN_BYTES:
        raise ValueError('owner chain would exceed byte limit')


@contextmanager
def locked(path):
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def syncdir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def atomic(path, raw):
    path = Path(path)
    if path.is_symlink(): raise ValueError('symlinked owner state')
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.owner-', delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(raw); f.flush(); os.fsync(f.fileno())
            temp.replace(path); syncdir(path.parent)
        finally: temp.unlink(missing_ok=True)


def safe_fields(key, question, answer, multiline=False):
    if any(not isinstance(s, str) or not s.strip() or any(c in s for c in '\r«»')
           or any((ord(c) < 32 and c != '\n') or ord(c) == 127 for c in s) for s in (key, question, answer)):
        raise ValueError('owner fields must be nonempty without guillemets/control characters')
    if (not multiline and any('\n' in s for s in (question,answer))):
        raise ValueError('Telegram owner fields must be single lines')
    if '\n' in key or any(line.startswith('- ') for value in (question,answer) for line in value.split('\n')[1:]):
        raise ValueError('owner header must be a single line and continuations cannot introduce ledger entries')
    if ' Question:' in key or ' TELEGRAM ' in key or key.startswith('TELEGRAM '):
        raise ValueError('reserved owner header token')
    m = re.fullmatch(r'GITHUB-APPROVAL pr=#([0-9]+) head=([0-9a-f]{40}) diff=([0-9a-f]{64})', key)
    if m and any(s not in question for s in ('#'+m[1], m[2][:12], m[3][:12])):
        raise ValueError('question must name PR, head and diff')


def record(ledger, chain, plan, key, question, answer, marker='', timestamp=None, origin=None, state=None):
    """Recover only our journaled append; never absorb unrelated unchained lines."""
    if origin not in (None, 'central', 'worker'):
        raise ValueError('invalid owner origin')
    safe_fields(key, question, answer, multiline=not marker)
    ledger, chain, plan = map(Path, (ledger, chain, plan))
    journal = ledger.with_name(ledger.name+'.owner-record.pending.json')
    with locked(str(ledger)+'.owner-record.lock'):
        directory = os.open(chain.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            try:
                raw = records.read(journal, MAX_PENDING_BYTES, missing=None)
            except OSError as e:
                if e.errno == errno.ELOOP:
                    raise ValueError('regular bounded repair record required: ' + journal.name) from e
                raise
            if raw is not None:
                try:
                    pending = json.loads(raw)
                except (json.JSONDecodeError, RecursionError) as e:
                    raise ValueError('owner pending journal malformed JSON') from e
                if not isinstance(pending, dict):
                    raise ValueError('owner pending journal must be an object')
                journal_origin = pending.get('origin')
                if journal_origin not in (None, 'central', 'worker'):
                    raise ValueError('invalid owner origin in pending journal')
                if (journal_origin is not None and pending.get('receipt_required') and
                        not _origin_allowed(journal_origin, ledger, chain, plan, state)):
                    raise ValueError('owner rollout receipt invalid')
                if journal_origin == 'worker' and not _origin_allowed(
                        journal_origin, ledger, chain, plan, state):
                    raise ValueError('worker origin requires a validated rollout receipt')
                _finish(ledger, chain, plan, pending)
                journal.unlink(); syncdir(journal.parent)
            old, ledger_bytes = _snapshot(ledger, MAX_LEDGER_BYTES, with_size=True)
            chain_text = _snapshot(chain, MAX_CHAIN_BYTES)
            policy = _policy(plan, chain_text)
            expected = CHAIN.inventory(old, policy)
            head = CHAIN.verify(chain_text, expected)
            authorized_origin = origin is not None and _origin_allowed(origin, ledger, chain, plan, state)
            if origin == 'worker' and not authorized_origin:
                raise ValueError('worker origin requires a validated rollout receipt')
            if marker.startswith('WORKER question_id='):
                matching = [(row, json.loads(row[4])) for row in CHAIN.decode(chain_text)
                            if f' {marker} Question:' in json.loads(row[4])]
                if matching:
                    row, block = matching[0]
                    if (len(matching) != 1 or CHAIN.row_origin(row) != 'worker' or
                            f' OWNER chat {key} {marker} Question:' not in block or
                            not block.endswith(f' Question: «{question}» Answer verbatim: «{answer}»')):
                        raise ValueError('worker receipt identity collision')
                    return receipt(int(row[1].split('-')[0]), block)
            # Worker question identity stays distinct from Telegram update identity.
            # Telegram update identity is a durable idempotency key, including
            # recovery after record() completed but the outbox wasn't saved.
            if marker:
                found = [(span, b) for span, b in [(r[1], json.loads(r[4])) for r in expected]
                         if ' '+marker.split(' message_id=', 1)[0]+' ' in b]
                if found:
                    if (len(found) != 1 or f' OWNER chat {key} {marker} Question:' not in found[0][1] or
                        not found[0][1].endswith(f' Question: «{question}» Answer verbatim: «{answer}»')):
                        raise ValueError('Telegram receipt identity collision')
                    span, block = found[0]
                    return receipt(int(span.split('-')[0]), block)
            stamp = timestamp or datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
            block = f'- {stamp} OWNER chat {key}'+(' '+marker if marker else '')+f' Question: «{question}» Answer verbatim: «{answer}»'
            # Separate a prior continuation/EOF from the new top-level entry.
            addition = ('' if not old or old.endswith('\n') else '\n')+block+'\n'
            line = old.count('\n')+(1 if not old or old.endswith('\n') else 2)
            pending = dict(before_length=len(old), before_sha256=CHAIN.digest(old), after_sha256=CHAIN.digest(old+addition),
                           addition=addition, line=line, stamp=stamp, head=head, block=block)
            if origin is not None:
                pending['origin'] = origin
            if authorized_origin:
                pending['receipt_required'] = True
            raw_pending = json.dumps(pending, ensure_ascii=False).encode()
            if len(raw_pending) > MAX_PENDING_BYTES:
                raise ValueError('owner record too large to journal recoverably')
            _check_proposed(old, chain_text, policy, pending, addition=addition, ledger_bytes=ledger_bytes)
            atomic(journal, raw_pending)
            _finish(ledger, chain, plan, pending)
            journal.unlink(); syncdir(journal.parent)
            return receipt(pending['line'], block)
        finally: os.close(directory)


def receipt(line, block):
    return dict(line=line, timestamp=CHAIN.OWNER.match(block)[1],
                reference='ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+str(line), block=block)


def _finish(ledger, chain, plan, pending):
    old, ledger_bytes = _snapshot(ledger, MAX_LEDGER_BYTES, with_size=True)
    chain_text = _snapshot(chain, MAX_CHAIN_BYTES)
    policy = _policy(plan, chain_text)
    if CHAIN.digest(old) == pending['before_sha256']:
        _check_proposed(old, chain_text, policy, pending, addition=pending['addition'], ledger_bytes=ledger_bytes)
        with ledger.open('a') as f:
            f.write(pending['addition']); f.flush(); os.fsync(f.fileno())
        return _finish(ledger, chain, plan, pending)
    else:
        # Bind the unchanged prefix and exact reserved append, allowing complete
        # later supervisor records. Never interpret a suffix as our transaction.
        length = pending.get('before_length')
        if length is None:
            # Upgrade an already appended legacy journal without trusting its
            # line alone: reconstruct the prefix and check both original hashes.
            lines = old.splitlines(keepends=True)
            start = sum(map(len, lines[:pending['line']-1]))
            length = start - (1 if pending['addition'].startswith('\n') else 0)
        end = length + len(pending['addition'])
        if length < 0 or CHAIN.digest(old[:length]) != pending['before_sha256']:
            raise ValueError('owner transaction ledger changed; manual recovery required')
        if old[length:end] != pending['addition'] or CHAIN.digest(old[:end]) != pending['after_sha256']:
            # Intent persisted before append: a status writer may have extended
            # the old EOF. Re-reserve the same immutable owner block only after
            # proving the suffix contains no owner append (complete or partial).
            before = CHAIN.inventory(old[:length], policy)
            current = CHAIN.inventory(old, policy)
            added = [row for row in current if row not in before]
            own = [row for row in added if json.loads(row[4]) == pending['block']]
            if own:
                # The O_APPEND may have landed after another complete status
                # entry. Locate only our immutable block, never another answer.
                if len(own) != 1 or len(added) != 1:
                    raise ValueError('owner transaction reserved span differs')
                line = int(own[0][1].split('-')[0])
                prefix = ''.join(old.splitlines(keepends=True)[:line-1])
                addition = pending['block']+'\n'
                if old[len(prefix):len(prefix)+len(addition)] != addition:
                    raise ValueError('owner transaction reserved span differs')
                pending.update(before_length=len(prefix), before_sha256=CHAIN.digest(prefix),
                               after_sha256=CHAIN.digest(prefix+addition), addition=addition, line=line)
                _check_proposed(old, chain_text, policy, pending, ledger_bytes=ledger_bytes)
                atomic(ledger.with_name(ledger.name+'.owner-record.pending.json'),
                       json.dumps(pending, ensure_ascii=False).encode())
            else:
                if current != before:
                    raise ValueError('owner transaction reserved span differs')
                CHAIN.verify(_snapshot(chain, MAX_CHAIN_BYTES), current, expected_head=pending['head'])
                suffix = old[length:]
                if not old[:length].endswith('\n') and suffix.startswith('\n'): suffix = suffix[1:]
                if suffix and (not suffix.startswith('- ') or not suffix.endswith('\n')):
                    raise ValueError('owner transaction suffix is not a complete ledger entry')
                addition = ('' if not old or old.endswith('\n') else '\n')+pending['block']+'\n'
                pending.update(before_length=len(old), before_sha256=CHAIN.digest(old),
                               after_sha256=CHAIN.digest(old+addition), addition=addition,
                               line=old.count('\n')+(1 if not old or old.endswith('\n') else 2))
                _check_proposed(old, chain_text, policy, pending, addition=addition, ledger_bytes=ledger_bytes)
                atomic(ledger.with_name(ledger.name+'.owner-record.pending.json'),
                       json.dumps(pending, ensure_ascii=False).encode())
                with ledger.open('a') as f:
                    f.write(addition); f.flush(); os.fsync(f.fileno())
                return _finish(ledger, chain, plan, pending)
    _check_proposed(old, chain_text, policy, pending, ledger_bytes=ledger_bytes)
    expected = CHAIN.inventory(_snapshot(ledger, MAX_LEDGER_BYTES), policy)
    reserved = [r for r in expected if r[1].split('-')[0] == str(pending['line'])]
    if len(reserved) != 1 or json.loads(reserved[0][4]) != pending['block']:
        raise ValueError('owner transaction reserved span differs')
    marker = re.search(r' TELEGRAM update_id=([^ ]+) ', pending['block'])
    if marker and sum(marker[0] in json.loads(r[4]) for r in expected) != 1:
        raise ValueError('Telegram receipt identity collision')
    text = _snapshot(chain, MAX_CHAIN_BYTES)
    rows = CHAIN.decode(text)
    matches = [r for r in rows if r[1].split('-')[0] == str(pending['line']) and json.loads(r[4]) == pending['block']]
    if not matches:
        rows = CHAIN.append_one(text, expected, pending['line'], pending['stamp'], pending['head'],
                                origin=_append_origin(pending))
        CHAIN.verify(CHAIN.encode(rows), expected)
        atomic(chain, CHAIN.encode(rows).encode())
    else:
        if len(matches) != 1:
            raise ValueError('owner transaction reserved span differs')
        row = matches[0]
        index = int(row[0]) - 1
        previous = '' if index == 0 else rows[index - 1][3]
        chosen = next((item for item in expected
                       if item[1].split('-')[0] == str(pending['line'])), None)
        if chosen is None:
            raise ValueError('owner transaction reserved span differs')
        block = json.loads(chosen[4])
        origin = _append_origin(pending)
        head = CHAIN.digest(previous + block) if origin is None else CHAIN.origin_digest(previous, block, origin)
        expected_row = [str(index + 1), chosen[1], chosen[2], head, chosen[4]]
        if origin is not None:
            expected_row.append(origin)
        if row != expected_row:
            raise ValueError('owner transaction stored row differs')
    CHAIN.verify(CHAIN.encode(rows), expected)


def main():
    import argparse
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('key'); p.add_argument('question'); p.add_argument('answer')
    p.add_argument('--ledger', default=os.environ.get('LEDGER', '/home/khalid/work/codex-tasks/claude-ledger.md'))
    p.add_argument('--chain', default=os.environ.get('OWNER_CHAIN', '/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    p.add_argument('--plan', default=os.environ.get('OWNER_CHAIN_PLAN', '/home/khalid/work/codex-tasks/master-plan-v53.json'))
    a = p.parse_args()
    try:
        r = record(a.ledger, a.chain, a.plan, a.key, a.question, a.answer)
        print(f"recorded line {r['line']} ({a.key}) at {r['timestamp']}")
    except (OSError, ValueError, KeyError, TypeError) as e: p.exit(1, 'owner record refused: '+str(e)+'\n')


if __name__ == '__main__': main()
