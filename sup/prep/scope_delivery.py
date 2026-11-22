#!/usr/bin/env python3
"""Deliver a repair scope gap through the central owner Telegram outbox."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


def canonical_paths(raw):
    try:
        paths = raw.decode('utf-8').splitlines()
        if not paths or any(not p for p in paths): raise ValueError
        for path in paths:
            item = PurePosixPath(path)
            if (str(item) != path or item == PurePosixPath('.') or item.is_absolute() or '..' in item.parts or
                    any(c in path for c in '*?[]\\') or
                    any(ord(c) < 32 or ord(c) == 127 for c in path)):
                raise ValueError
        if len(set(paths)) != len(paths): raise ValueError
        return sorted(paths)
    except (UnicodeError, ValueError):
        raise ValueError('invalid scope paths') from None


def deliver(state, pr, payload, ask=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pr_lifecycle import scope_blocker
    if not re.fullmatch(r'[1-9][0-9]*', str(pr)): raise ValueError('invalid PR')
    paths = canonical_paths(base64.b64decode(payload, validate=True))
    state = Path(state)
    incident = state / f'ESCALATE-{pr}'
    if incident.is_symlink() or not incident.is_file(): raise ValueError('scope incident missing')
    incident_bytes = incident.read_bytes()
    header = f'{pr} SCOPE_UPDATE_REQUIRED '.encode()
    if not scope_blocker(incident_bytes, int(pr), paths) or not incident_bytes.startswith(header):
        raise ValueError('scope incident differs')
    incident_paths = canonical_paths(incident_bytes[len(header):].removesuffix(b'\n'))
    if incident_paths != paths: raise ValueError('scope incident differs')
    array_text = json.dumps(paths, ensure_ascii=True)
    array = array_text.encode('utf-8')
    key = f'SCOPE-UPDATE pr=#{pr} paths={hashlib.sha256(array).hexdigest()}'
    question = f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #{pr}: {array_text}?'
    if ask is None:
        ask = ['bash', str(Path(__file__).resolve().parents[1] / 'owner-ask.sh'), key, question]
    result = subprocess.run(ask, env=dict(os.environ, OWNER_APPROVAL_STATE=str(state)),
                            capture_output=True, timeout=60)
    if result.returncode: raise ValueError('scope owner ask refused or uncertain')
    receipt = json.loads(result.stdout)
    qid = hashlib.sha256(key.encode()).hexdigest()
    if receipt.get('question_id') != qid: raise ValueError('scope delivery receipt missing or mismatched')
    outbox = json.loads((state / 'owner-telegram-state.json').read_text())
    q = outbox['questions'][qid]
    if q.get('status') not in ('sent', 'recording', 'answered'):
        raise ValueError('scope owner ask refused or uncertain')
    if (q.get('key') != key or q.get('question') != question or
            receipt.get('message_id') != q.get('message_id')):
        raise ValueError('scope delivery receipt missing or mismatched')
    if q.get('scope_incident_sha256') != hashlib.sha256(incident_bytes).hexdigest():
        raise ValueError('scope incident receipt binding mismatch')
    return receipt


if __name__ == '__main__':
    try:
        encoded = sys.stdin.buffer.read().decode('ascii').strip()
        deliver(sys.argv[1], sys.argv[2], encoded)
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
