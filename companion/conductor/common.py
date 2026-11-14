"""Small local primitives. Errors intentionally never include raw API/log output."""
from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class ClosedError(RuntimeError):
    """An observation is incomplete: do not perform actions."""


def stamp(value=None):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc)
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)


def iso(value=None):
    return stamp(value).isoformat(timespec='seconds').replace('+00:00', 'Z')


def load_json(path, default=None):
    if not Path(path).exists():
        return {} if default is None else default
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise ClosedError(f'invalid local JSON: {Path(path).name}') from exc


def atomic_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_json(path, content):
    atomic_text(path, json.dumps(content, ensure_ascii=False, indent=2) + '\n')


@contextmanager
def lock(path, blocking=False):
    with Path(path).open('a+') as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError as exc:
            raise ClosedError(f'lock held: {Path(path).name}') from exc
        yield file


def safe(text):
    """Defense in depth for human-authored headers; raw commands/logs stay local."""
    text = str(text).replace('\x00', '')
    text = re.sub(r'(?i)\b(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{16,})\b', '[REDACTED]', text)
    text = re.sub(r'(?i)\b(password|secret|token|api[_-]?key|authorization)\s*[:=]\s*\S+', r'\1=[REDACTED]', text)
    text = re.sub(r'(?i)(postgres(?:ql)?://)[^\s]+', r'\1[REDACTED]', text)
    text = re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*', '[REDACTED PRIVATE MATERIAL]', text)
    return text.strip()


def action(identifier, what, why, next_step, priority=2, kind='claude', at=None):
    return dict(id=identifier, what=safe(what), why=safe(why), next=safe(next_step),
                priority=priority, kind=kind, at=iso(at))


def dedupe(actions, old=None):
    previous = (old or {}).get('action_history', {})
    found = {}
    for item in actions:
        if item['id'] in found:
            continue
        prev = previous.get(item['id'])
        signature = [item[key] for key in ('what', 'why', 'next', 'kind', 'priority')]
        if prev and prev.get('signature') == signature:
            item['at'] = prev['at']
        found[item['id']] = item
    result = sorted(found.values(), key=lambda item: (stamp(item['at']), -item['priority'], item['id']), reverse=True)
    history = {item['id']: {'at': item['at'], 'signature': [item[key] for key in ('what', 'why', 'next', 'kind', 'priority')]} for item in result}
    return result, history
