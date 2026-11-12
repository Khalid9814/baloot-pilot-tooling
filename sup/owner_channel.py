"""Read-only Telegram receipt and approval-mode enforcement for every Owner gate."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

MARKER = re.compile(r' TELEGRAM update_id=([0-9]+) message_id=([1-9][0-9]*) from=([1-9][0-9]*) raw_sha256=([0-9a-f]{64}) question_sha256=([0-9a-f]{64})(?= Question:)')


def callback_answers(question):
    if re.fullmatch(r'Choose packet for [A-Za-z0-9][A-Za-z0-9._-]*: A \(Codex\) or B \(Claude\)\?', question):
        return {'A': 'A', 'B': 'B'}
    return {'a': 'اعتمد', 'r': 'لا'}


def state_root(state=None):
    return Path(state if state is not None else os.environ.get('OWNER_APPROVAL_STATE', Path(__file__).resolve().parent.parent/'baloot-state'))


def read(path):
    if path.is_symlink(): raise ValueError('symlinked owner channel evidence')
    return path.read_bytes()


def require(block, rows, state=None, read_file=None, selected_span=None):
    root = state_root(state)
    # Provider readers include mode, cutover and archives in admission snapshots.
    def raw(path, missing=None):
        if read_file is not None: return read_file(path, missing=missing)
        if path.is_symlink(): raise ValueError('symlinked owner channel evidence')
        if not path.exists() and missing is not None: return missing
        return read(path)
    mode = raw(root/'owner-approval-mode', b'both\n').decode().strip()
    if mode not in ('both', 'telegram-only'): raise ValueError('invalid owner approval mode')
    grandfathered = False
    if mode == 'telegram-only':
        boundary = json.loads(raw(root/'owner-approval-cutover.json'))
        n = boundary['rows']
        if type(n) is not int or n < 14 or n > len(rows) or rows[n-1][3] != boundary['head']:
            raise ValueError('invalid owner approval cutover anchor')
        grandfathered = any(r[1] == selected_span and json.loads(r[4]) == block for r in rows[:n])
    marker = MARKER.search(block)
    if not marker:
        if ' TELEGRAM ' in block.split(' Question:', 1)[0]: raise ValueError('malformed TELEGRAM marker')
        if mode == 'telegram-only' and not grandfathered: raise ValueError('new owner block requires TELEGRAM channel')
        return
    uid, mid, sender, digest, qhash = marker.groups()
    path = root/'owner-telegram'/f'{uid}.json'
    if read_file is None and path.parent.is_symlink(): raise ValueError('symlinked Telegram archive directory')
    data = raw(path)
    if read_file is None and (stat.S_IMODE(path.stat().st_mode) != 0o600 or path.stat().st_uid != os.getuid()):
        raise ValueError('unsafe Telegram archive permissions/owner')
    if hashlib.sha256(data).hexdigest() != digest: raise ValueError('Telegram archive sha256 mismatch')
    update = json.loads(data)
    c = update['callback_query']; message = c['message']
    if (type(update['update_id']) is not int or update['update_id'] != int(uid) or
        type(c['from']['id']) is not int or c['from']['id'] != int(sender) or
        type(message['chat']['id']) is not int or message['chat']['id'] != int(sender) or
        type(message['message_id']) is not int or message['message_id'] != int(mid)):
        raise ValueError('Telegram archive identity mismatch')
    from plan_owner import PAIR
    pair = PAIR.fullmatch(block)
    if not pair or hashlib.sha256(pair[2].encode()).hexdigest() != qhash or message.get('text') != pair[2]:
        raise ValueError('Telegram archived question mismatch')
    callback = re.fullmatch(r'ot:([0-9a-f]{32}):([arAB])', c['data'])
    answers = callback_answers(pair[2])
    if not callback or callback[2] not in answers or pair[3] != answers[callback[2]]:
        raise ValueError('Telegram archived answer mismatch')
