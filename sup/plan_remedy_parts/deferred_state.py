"""Bounded capture and removal of a reserved remedy's deferral record."""
import errno
import json
import os
import stat


MAX_BYTES = 65536


def clear_deferral(path, key, writer):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    try:
        fd = os.open(path, flags)
    except FileNotFoundError:
        return
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('deferred registry refuses symlink') from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('deferred registry is not a regular file')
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
        raise ValueError('deferred registry exceeds 65536 bytes')
    try:
        deferred = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('invalid deferred registry JSON') from exc
    if not isinstance(deferred, dict):
        raise ValueError('invalid deferred registry: expected object')
    deferred.pop(key, None)
    writer(path, deferred)
