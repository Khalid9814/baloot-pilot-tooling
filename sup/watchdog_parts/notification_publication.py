"""Recover publisher state and outbox together before importing any effects."""
import json
import os
from .notification_delivery import MAX_BYTES,locked,read,save,sha
from .notification_paths import watchdog_directory
from .notification_source import encode_source


def current(path):
    return read(path) if path.exists() or path.is_symlink() else None


def digest(raw):return None if raw is None else sha(raw)


def recover_locked(directory):
    directory=watchdog_directory(directory);path=directory/'.notification-publication.json'
    if not path.exists() and not path.is_symlink():return
    row=json.loads(read(path));out=directory/'outbox.txt';state=directory/'state.json'
    if (not isinstance(row,dict) or row.get('version')!=1 or not isinstance(row.get('state'),dict) or
            row.get('outbox') is not None and not isinstance(row['outbox'],str)):
        raise ValueError('malformed notification publication retained')
    target=None if row['outbox'] is None else row['outbox'].encode()
    state_raw=json.dumps(row['state'],sort_keys=True).encode()
    actual_out=current(out);actual_state=current(state)
    if digest(actual_out) not in (row['before_outbox'],digest(target)) or digest(actual_state) not in (row['before_state'],sha(state_raw)):
        raise ValueError('notification publication changed; reconciliation required')
    if actual_out!=target:
        if target is None:raise ValueError('notification publication cannot remove unexpected input')
        save(out,target.decode(),text=True)
    if actual_state!=state_raw:save(state,row['state'])
    path.unlink()
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def recover_publication(directory):
    directory=watchdog_directory(directory)
    with locked(directory/'.notification-source.lock'):recover_locked(directory)


def commit_publication(directory,lines,state):
    directory=watchdog_directory(directory)
    with locked(directory/'.notification-source.lock'):
        recover_locked(directory);raw=current(directory/'outbox.txt')
        if raw and not raw.endswith(b'\n'):raise ValueError('partial notification outbox retained')
        target=(raw or b'')+encode_source(lines) if lines else raw
        row=dict(version=1,before_outbox=digest(raw),before_state=digest(current(directory/'state.json')),
            outbox=None if target is None else target.decode(),state=state)
        if len(json.dumps(row,sort_keys=True).encode())>MAX_BYTES:raise ValueError('notification publication transaction oversized')
        save(directory/'.notification-publication.json',row)
        recover_locked(directory)
