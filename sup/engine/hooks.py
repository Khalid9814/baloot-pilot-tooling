"""Load trusted hook records and return checked pathnames without executing them.

The selected path is checked when it is returned. The path is not an open file
descriptor, so a later caller open observes the filesystem at that later time.
"""
# LIBRARY_ADMISSION: duplicate JSON key refusal | json | json.loads(document, object_pairs_hook=unique_pairs) |
#   Python 3.12 json reference, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: JSON decoding | json | json.loads, JSONDecodeError |
#   Python 3.12 json reference, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: JSON Schema validation | jsonschema@4.10.3 | Draft202012Validator, iter_errors |
#   jsonschema 4.10.3 validate documentation, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: project name grammar | re | re.fullmatch |
#   Python 3.12 re reference, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: descriptor-safe regular file access | os | os.open, os.fstat, os.read, os.close |
#   Python 3.12 os reference, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: filesystem flags and error classification | os, errno, stat |
#   os.O_RDONLY, os.O_DIRECTORY, os.O_NOFOLLOW, os.O_NONBLOCK, os.O_CLOEXEC, errno.ENOENT, stat.S_ISREG |
#   Python 3.12 os, errno, and stat references, checked 2026-12-02 | sup/engine/hooks.py
# LIBRARY_ADMISSION: hook path construction | pathlib | Path, Path.resolve, Path.joinpath, Path.absolute |
#   Python 3.12 pathlib reference, checked 2026-12-02 | sup/engine/hooks.py

import errno
import json
import os
from pathlib import Path
import re
import stat

from jsonschema import Draft202012Validator

POINTS = ('gate', 'commands', 'source', 'review')
MAX_BYTES = 4096
ENGINE_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = {
    'type': 'object',
    'required': ['schema', 'project', 'hooks'],
    'additionalProperties': False,
    'properties': {
        'schema': {'const': 1},
        'project': {'type': 'string', 'pattern': r'^[a-z0-9][a-z0-9-]{0,63}\Z'},
        'hooks': {
            'type': 'object',
            'additionalProperties': False,
            'patternProperties': {
                r'^(gate|commands|source|review)\Z': {
                    'type': 'string',
                    'pattern': r'^[a-z0-9][a-z0-9-]{0,63}\Z',
                },
            },
        },
    },
}
TRUSTED = {point: {} for point in POINTS}


class HookError(ValueError):
    """A project hook contract or trusted path was refused."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _open_regular(root, parts):
    if not parts or any(part in ('', '.', '..') or '/' in part for part in parts):
        raise HookError('hooks: unsafe path')
    directory = None
    descriptor = None
    try:
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        for part in parts[:-1]:
            child = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=directory,
            )
            os.close(directory)
            directory = child
        descriptor = os.open(
            parts[-1],
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=directory,
        )
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise HookError('hooks: unsafe path')
        return descriptor
    except OSError as exc:
        if descriptor is not None:
            os.close(descriptor)
        if exc.errno == errno.ENOENT:
            raise HookError('hooks: file not found') from exc
        raise HookError('hooks: unsafe path') from exc
    except HookError:
        if descriptor is not None:
            os.close(descriptor)
        raise
    finally:
        if directory is not None:
            os.close(directory)


def _read_regular(root, parts):
    descriptor = _open_regular(root, parts)
    try:
        chunks = []
        remaining = MAX_BYTES + 1
        while remaining:
            chunk = os.read(descriptor, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b''.join(chunks)
    finally:
        os.close(descriptor)


def load_project_hooks(name, root=ENGINE_ROOT):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', name):
        raise HookError('hooks: invalid project name')
    raw = _read_regular(root, ('projects', name, 'module.json'))
    if len(raw) > MAX_BYTES:
        raise HookError('hooks: module.json too large')
    try:
        document = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError as exc:
        raise HookError('hooks: module.json is not valid UTF-8') from exc
    def unique_pairs(pairs):
        try:
            return _unique_object(pairs)
        except ValueError as exc:
            raise HookError('hooks: duplicate key in module.json') from exc

    try:
        record = json.loads(document, object_pairs_hook=unique_pairs)
    except HookError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise HookError('hooks: module.json is not valid JSON') from exc
    if list(Draft202012Validator(SCHEMA).iter_errors(record)):
        raise HookError('hooks: module.json does not match the contract')
    if record['project'] != name:
        raise HookError('hooks: project name does not match directory')
    return record['hooks']


def project_hook(name, point, root=ENGINE_ROOT):
    if point not in POINTS:
        raise HookError('hooks: unknown hook point')
    hooks = load_project_hooks(name, root=root)
    hook_id = hooks.get(point)
    if hook_id is None:
        return None
    parts = TRUSTED[point].get(hook_id)
    if parts is None:
        raise HookError('hooks: module is not in the trusted list')
    descriptor = _open_regular(root, parts)
    os.close(descriptor)
    return Path(root).joinpath(*parts).absolute()
