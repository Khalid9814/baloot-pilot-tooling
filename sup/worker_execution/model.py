"""Pure raw layout; links are resolved against inventory, never host targets."""
import hashlib
import json
import os
from pathlib import PurePosixPath

from code_generation import generation_identity, pilot_runtime_member
from landing import COMPANION_RUNTIME

SCHEMA = 'raw-worker-execution/1'
CANONICAL = '/home/khalid/work/'


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def code_member(name):
    if not isinstance(name, str):raise ValueError('non-string raw member')
    path = PurePosixPath(name)
    if (path.is_absolute() or path.as_posix() != name or '..' in path.parts or
            len(path.parts) < 2 or path.parts[0] not in ('baloot-autopilot3', 'codex-tasks')):
        raise ValueError('unsafe raw member: '+name)
    relative = PurePosixPath(*path.parts[1:])
    if path.parts[0] == 'baloot-autopilot3':
        if pilot_runtime_member(relative):raise ValueError('runtime in raw source: '+name)
    elif any(str(relative) == p or str(relative).startswith(p+'/') for p in COMPANION_RUNTIME):
        raise ValueError('companion runtime in raw source: '+name)
    return path


def raw_layout(contents, modes, types):
    """Return derived view rows; preserve every regular byte/link payload."""
    if not contents or set(contents) != set(modes) or set(contents) != set(types):
        raise ValueError('complete explicit raw inventory required')
    rows = {}
    for name, raw in contents.items():
        code_member(name)
        mode = modes[name];kind = types[name]
        if (not isinstance(raw, bytes) or type(mode) is not int or mode < 0 or mode > 0o777 or
                kind not in ('file', 'symlink') or (kind == 'symlink' and mode != 0o777)):
            raise ValueError('unsupported raw type/mode: '+name)
        rows[name] = dict(type=kind, source_mode=mode, mode=mode & ~0o222 if kind == 'file' else mode,
                          sha256=digest(raw))
        if kind == 'symlink':
            target = os.fsdecode(raw)
            if not target or '\0' in target:raise ValueError('invalid raw link payload')
            rows[name]['target'] = target
    for name in list(rows):
        for parent in PurePosixPath(name).parents:
            if str(parent) == '.':continue
            key = str(parent)
            if key in rows and rows[key]['type'] != 'directory':raise ValueError('overlapping raw member: '+key)
            rows[key] = dict(type='directory', mode=0o555)

    def resolve(name):
        pending = name.split('/');resolved = [];followed = 0
        while pending:
            part = pending.pop(0)
            if part in ('', '.'):continue
            if part == '..':
                if not resolved:raise ValueError('raw link escapes code roots')
                resolved.pop();continue
            prefix = '/'.join((*resolved, part));row = rows.get(prefix)
            if row is None:raise ValueError('unmanaged raw link target: '+prefix)
            if row['type'] == 'symlink':
                followed += 1
                if followed > 40:raise ValueError('raw link cycle or excessive chain')
                target = row['target']
                if target.startswith('/'):
                    if not target.startswith(CANONICAL):raise ValueError('external raw link')
                    target = target[len(CANONICAL):]
                    resolved = []
                pending = target.split('/')+pending
                continue
            if pending and row['type'] != 'directory':raise ValueError('raw link traverses file')
            resolved.append(part)
        if not resolved:raise ValueError('raw link targets outside code roots')
        return rows['/'.join(resolved)]['type']

    for name, row in rows.items():
        if row['type'] == 'symlink':resolve(name)
    return rows


def source_identity(contents, commit, modes, types):
    """Retain the established v2 SOURCE identity, separate from view digest."""
    return generation_identity(contents, commit, modes, types)
