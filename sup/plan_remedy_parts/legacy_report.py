"""Bounded reader for the legacy chooser's captured output."""
import errno
import json
import os
import stat


MAX_BYTES = 1048576


def read_legacy_report(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError('legacy chooser report must be a regular non-symlink file') from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('legacy chooser report must be a regular non-symlink file')
        chunks = []
        remaining = MAX_BYTES + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise ValueError('legacy chooser report exceeds 1048576 bytes')
    try:
        lines = raw.decode('utf-8').splitlines()
        matches = []
        for line in lines:
            if line.startswith('plan-next: {'):
                matches.append(json.loads(line[len('plan-next: '):]))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('legacy chooser report must contain exactly one complete object') from exc
    actionable = [result for result in matches if result.get('result') == 'PACKET_REQUEST']
    if len(actionable) > 1:
        raise ValueError('legacy chooser report must contain exactly one complete object')
    return actionable[0] if actionable else {}
