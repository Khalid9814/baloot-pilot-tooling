"""Bounded capture and validation for digest-bound action results."""
import errno
import hashlib
import json
import os
from pathlib import Path

from scope_production.storage import read_regular


MAX_RESULT_BYTES = 16777216
ABSENT_ERRNOS = (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.ELOOP)
NONREGULAR = 'retained action result is not a regular file or exceeds 16777216 bytes'
NOT_OBJECT = 'retained action result must be one UTF-8 JSON object'


def read_retained_result(state, relative_path, saved):
    """Return a verified result, None for absent paths, or a named refusal."""
    target = Path(os.path.realpath(state)) / relative_path
    try:
        raw = read_regular(target, MAX_RESULT_BYTES)
    except OSError as error:
        if error.errno in ABSENT_ERRNOS:
            return None
        raise
    except ValueError as error:
        raise ValueError(NONREGULAR) from error
    if len(raw) != saved.get('result_bytes'):
        return None
    if hashlib.sha256(raw).hexdigest() != saved.get('result_sha256'):
        return None
    try:
        result = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError(NOT_OBJECT) from error
    if not isinstance(result, dict):
        raise ValueError(NOT_OBJECT)
    if 'slice' in result and not isinstance(result['slice'], dict):
        raise ValueError('retained action result slice must be an object')
    requests = result.get('packet_requests', [])
    if not isinstance(requests, list):
        raise ValueError('retained action result packet_requests must be a list')
    if any(not isinstance(request, dict) for request in requests):
        raise ValueError('retained action result request rows must be objects')
    return result
