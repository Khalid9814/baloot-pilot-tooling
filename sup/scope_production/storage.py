"""Scope artifact storage primitives; no producer, models or installation entry."""
import os
from pathlib import Path
import tempfile
from .contract import PREFIX, MAX_TOTAL_BYTES, encoded, sha


def regular_directory(path):
    path = Path(path)
    for part in (path, *path.parents):
        if part.is_symlink(): raise ValueError('symlinked scope state directory')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def atomic(path, raw):
    path = Path(path)
    if path.is_symlink(): raise ValueError('symlinked scope transaction file')
    fd, name = tempfile.mkstemp(prefix='.scope-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out: out.write(raw); out.flush(); os.fsync(out.fileno())
        os.replace(name, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        if os.path.exists(name): os.unlink(name)


def immutable(path, raw):
    if path.is_symlink(): raise ValueError('symlinked scope evidence')
    if path.exists():
        if path.read_bytes() != raw: raise ValueError('immutable scope artifact collision')
        return
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as out: out.write(raw); out.flush(); os.fsync(out.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def retain(state, value):
    raw = encoded(value)
    if len(raw) > MAX_TOTAL_BYTES: raise ValueError('scope artifact exceeds byte budget')
    digest = sha(raw)
    directory = regular_directory(Path(state)/'plan-scope-artifacts')
    immutable(directory/(digest+'.json'), raw)
    return dict(evidence_url=PREFIX+digest, evidence_sha256=digest)
