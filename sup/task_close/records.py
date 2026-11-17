"""Bounded central records; absent, unsafe and conflicting are distinct outcomes."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from repair_lifecycle.records import read, digest

REPO='Khalid9814/baloot-platform'
ACTIVE={'reserved','branching','recovery-required','bound'}


def sid(value):
    if not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}',value):
        raise ValueError('invalid canonical terminal task code')
    return value


def root(state):
    from state_generation import state_root
    return state_root(Path(state))


def member(state,name):
    from state_generation import checked_member
    path=Path(name)
    if path.is_absolute() or '..' in path.parts:raise ValueError('unsafe terminal member')
    return checked_member(Path(state),Path(state)/path,'terminal member')


def load(path,limit=4*1024*1024):
    raw=read(path,limit)
    return None if raw is None else json.loads(raw)


def save(path,row):
    path=Path(path)
    if path.is_symlink():raise ValueError('symlink terminal publication')
    if len(json.dumps(row).encode())>4*1024*1024:raise ValueError('terminal retention budget reached')
    path.parent.mkdir(parents=True,exist_ok=True)
    from pr_lifecycle import save as atomic
    atomic(path,row,durable=True)
    # Persist newly introduced directory entries before releasing custody.
    fd=os.open(path.parent.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


@contextmanager
def locked(state):
    path=member(state,'.claimlock.mutex')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):os.close(fd);raise ValueError('regular terminal mutex required')
    with os.fdopen(fd,'a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX);yield


def task(state,code):
    row=load(member(state,'task-leases/'+sid(code)+'.json'))
    if (not isinstance(row,dict) or row.get('task_code')!=code or
            not re.fullmatch('[0-9a-f]{32}',str(row.get('generation',''))) or
            not isinstance(row.get('packet'),str) or not isinstance(row.get('identity'),dict)):
        raise ValueError('actual canonical task generation unavailable')
    return row


def packet(row):return hashlib.sha256(row['packet'].encode()).hexdigest()


def context(row):
    return dict(task_code=row['task_code'],generation=row['generation'],host=row['host'],
                identity={k:row['identity'][k] for k in ('pid','boot','created')})


def current(state,code,generation=None):
    row=task(state,code)
    if generation is not None and row['generation']!=generation:raise ValueError('stale terminal task generation')
    barrier=load(member(state,'.task-close/by-task/'+sid(code)+'-'+row['generation']+'.json'))
    if barrier is not None:raise ValueError('terminal task intent blocks later effects')
    if row.get('phase') not in ACTIVE or row.get('terminal_event') or row.get('terminal'):
        raise ValueError('terminal task generation cannot publish or resurrect')
    return row


def mutable(state,code,generation,holder=None):
    row=current(state,code,generation)
    if holder is not None and holder!=context(row):raise ValueError('stale task holder context')
    if row.get('effect_protocol')=='task-publication-v1':
        from .source_profiles import require
        require(state,row)
    return row


def event_path(state,event_id):
    if not re.fullmatch('[0-9a-f]{64}',str(event_id)):raise ValueError('invalid terminal event id')
    return member(state,'.task-close/events/'+event_id+'.json')


def journal_path(state,event_id):
    event_path(state,event_id)
    return member(state,'.task-close/journals/'+event_id+'.json')


def event(state,value):
    key=value if isinstance(value,str) else value.get('id')
    row=load(event_path(state,key))
    if (not isinstance(row,dict) or row.get('schema')!='task-terminal-event/v1' or
            row.get('id')!=key or digest(row.get('identity'))!=key or
            (not isinstance(value,str) and value!=row)):
        raise ValueError('immutable terminal event differs')
    return row


def belongs(row,identity):
    return (row.get('task_code')==identity['task_code'] and row.get('generation')==identity['generation'] and
            packet(row)==identity['packet_sha256'] and row.get('branch')==identity['branch'] and
            row.get('pr') in (None,identity['pr']))
