"""Host-local rollout records; never worker-owned state or Task publication.

An immutable reviewed record is published before its atomic pointer. Activation
sets restrictive compatibility history first; every interrupted ordering either
keeps the preceding decision or requires completion. Data alone is no authority:
the runtime reader rechecks the Owner, current context and expiration.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
import tempfile
from scope_production.storage import read_regular

def regular(path):return read_regular(path,65536)
from health_parts.merge_rollout_contract import digest,encoded,hex_value

LIMIT=65536


def directory(state,create=False):
    state=Path(state)
    if state.resolve(strict=True)!=state.absolute():raise ValueError('rollout state is not physical')
    path=state/'.merge-rollout'
    if create:path.mkdir(mode=0o700,exist_ok=True)
    row=path.lstat()
    if not stat.S_ISDIR(row.st_mode) or row.st_uid!=os.getuid() or row.st_mode & 0o077:
        raise ValueError('rollout record custody differs')
    return path


def read(path):
    raw=regular(path)
    if len(raw)>LIMIT:raise ValueError('rollout record bound exceeded')
    value=json.loads(raw)
    if encoded(value)!=raw:raise ValueError('rollout record is not canonical')
    return raw,value


def current(state):
    try:root=directory(state)
    except FileNotFoundError:return None,None
    try:raw,pointer=read(root/'current.json')
    except FileNotFoundError:return None,None
    if not isinstance(pointer,dict) or set(pointer)!={'schema','record_sha256'} or pointer['schema']!=1 or not hex_value(pointer['record_sha256'],64):
        raise ValueError('rollout pointer malformed')
    data,value=read(root/(pointer['record_sha256']+'.json'))
    if digest(data)!=pointer['record_sha256']:raise ValueError('rollout record digest differs')
    return digest(raw),value


@contextmanager
def locked(state):
    root=directory(state,True)
    fd=os.open(root/'lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError('rollout lock not regular')
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield root
    finally:os.close(fd)


def atomic(path,raw):
    path=Path(path)
    if path.is_symlink() or (path.exists() and not path.is_file()):raise ValueError('rollout target not regular')
    fd,name=tempfile.mkstemp(prefix='.rollout-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
        os.replace(name,path)
        directory_fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory_fd)
        finally:os.close(directory_fd)
    finally:Path(name).unlink(missing_ok=True)


def commit(state,expected,record,guard):
    """Only runtime supplies the live final guard; no serialized bypass field."""
    raw=encoded(record)
    if len(raw)>LIMIT:raise ValueError('rollout record bound exceeded')
    identity=digest(raw)
    with locked(state) as root:
        observed,previous=current(state)
        if observed!=expected:raise ValueError('rollout selection changed')
        guard()
        if previous==record:return identity
        # The first activation is never automatically weakened to staged.
        history=Path(state)/'merge-record-activated'
        if record['purpose']=='staged' and (history.exists() or history.is_symlink()):
            raise ValueError('prior activation cannot be downgraded to staged')
        target=root/(identity+'.json')
        if target.exists() or target.is_symlink():
            if regular(target)!=raw:raise ValueError('rollout immutable record conflicts')
        else:
            fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as out:out.write(raw);out.flush();os.fsync(out.fileno())
        guard()
        if record['purpose']=='activate':
            if history.is_symlink() or (history.exists() and not history.is_file()):
                raise ValueError('activation history is not regular')
            if not history.exists():atomic(history,b'activated\n')
            atomic(Path(state)/'enforce-merge-record',b'enforce\n')
        atomic(root/'current.json',encoded(dict(schema=1,record_sha256=identity)))
    return identity
