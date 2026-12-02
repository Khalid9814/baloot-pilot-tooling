"""Scope artifact storage primitives; no producer, models or installation entry."""
from contextlib import ExitStack
import os
import stat
from pathlib import Path
import tempfile
from .contract import PREFIX, MAX_TOTAL_BYTES, encoded, sha


def read_regular(path, limit):
    """Bounded content-addressed input, pinned ancestors and nonblocking leaf."""
    path=Path(os.path.abspath(path))
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    with ExitStack() as stack:
        directory=os.open(path.anchor,flags);stack.callback(os.close,directory)
        for part in path.parts[1:-1]:
            directory=os.open(part,flags,dir_fd=directory);stack.callback(os.close,directory)
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        try:
            stream=os.fdopen(fd,'rb')
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        with stream:
            before=os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size>limit:
                raise ValueError('scope content-addressed input is not regular or exceeds byte budget')
            raw=stream.read(limit+1);after=os.fstat(stream.fileno())
            fields=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
            if len(raw)>limit or len(raw)!=before.st_size or fields(before)!=fields(after):
                raise ValueError('scope content-addressed input changed or exceeds byte budget')
            return raw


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
    path = Path(path)
    if path.is_symlink(): raise ValueError('symlinked scope evidence')
    def check_existing():
        try: existing=read_regular(path,len(raw))
        except ValueError as error:
            raise ValueError('immutable scope artifact collision: '+str(error)) from error
        if existing!=raw:raise ValueError('immutable scope artifact collision')
    if path.exists():
        check_existing()
    else:
        fd, name = tempfile.mkstemp(prefix='.scope-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as out:
                if out.write(raw) != len(raw): raise OSError('short immutable scope artifact write')
                out.flush(); os.fsync(out.fileno())
            try: os.link(name, path, follow_symlinks=False)
            except FileExistsError:
                check_existing()
        finally:
            if os.path.exists(name): os.unlink(name)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def retain(state, value):
    raw = encoded(value)
    if len(raw) > MAX_TOTAL_BYTES: raise ValueError('scope artifact exceeds byte budget')
    digest = sha(raw)
    directory = regular_directory(Path(state)/'plan-scope-artifacts')
    immutable(directory/(digest+'.json'), raw)
    return dict(evidence_url=PREFIX+digest, evidence_sha256=digest)
