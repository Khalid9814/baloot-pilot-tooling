"""Stable local projection stamps and bulk CAS under the shared claim mutex.

Every conforming producer/consumer holds that mutex. POSIX unlink has no inode
predicate: this does not claim atomic compare-unlink against an out-of-mutex
host writer. No remote target or ACK is interpreted by these local helpers.
"""
from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import re
import stat
from . import records

LIMIT = 4 * 1024 * 1024
MAX_TARGETS = 64
FIELDS = ('sha256', 'device', 'inode', 'size', 'mtime_ns', 'ctime_ns')
_FAMILY = re.compile(r'(?:claims/slot[1-9][0-9]*|task-lease-slot[1-9][0-9]*\.json|'
    r'priority-task\.(?:inflight|taken)-slot[1-9][0-9]*-[^/]+\.md|working-[1-9][0-9]*|'
    r'task-leases/[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.md|\.working-stage-[0-9a-f]{32})')


def name(value):
    if not isinstance(value, str) or not _FAMILY.fullmatch(value):
        raise ValueError('unrecognized local Task projection family')
    return value


def validate(value):
    if (not isinstance(value, dict) or set(value) not in
            (set(FIELDS) | {'path'}, set(FIELDS) | {'path', 'host'}) or
            value.get('host', 'khalidWorks') != 'khalidWorks'):
        raise ValueError('local Task projection needs a captured inode stamp')
    name(value['path'])
    if (not isinstance(value['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['sha256']) or
            any(type(value[k]) is not int or value[k] < 0 for k in FIELDS[1:]) or
            value['inode'] <= 0 or value['size'] > LIMIT):
        raise ValueError('invalid local Task projection stamp')
    return {key: value[key] for key in FIELDS}


def check_count(values):
    # One slot is always reserved for the canonical packet projection.
    if not isinstance(values,(list,tuple)) or any(not isinstance(v,dict) for v in values):
        raise ValueError('local Task projection inventory malformed')
    if sum(v.get('host','khalidWorks')!='sknana' for v in values)+1>MAX_TARGETS:
        raise ValueError('local projection admission exceeds retirement bound')


def _stamp(info):
    return dict(device=info.st_dev, inode=info.st_ino, size=info.st_size,
                mtime_ns=info.st_mtime_ns, ctime_ns=info.st_ctime_ns)


def _stable(info):
    return _stamp(info), info.st_mode, info.st_uid, info.st_nlink


@contextmanager
def parent(state, relative):
    """Hold physical parent descriptors; a missing parent means true absence."""
    name(relative)
    state = records.root(state)
    records.member(state, relative)
    opened = []
    try:
        current = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        opened.append(current)
        for component in Path(relative).parts[:-1]:
            try:
                current = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                  dir_fd=current)
            except FileNotFoundError:
                yield None
                return
            opened.append(current)
        yield current
    finally:
        for fd in reversed(opened):
            os.close(fd)


def read_at(directory, leaf):
    if directory is None:
        return None, None
    try:
        before = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None, None
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > LIMIT:
        raise ValueError('unsafe or oversized local Task projection')
    try:
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    except FileNotFoundError as error:
        raise ValueError('local Task projection disappeared before read') from error
    try:
        if _stable(os.fstat(fd)) != _stable(before):
            raise ValueError('local Task projection changed before read')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT or _stable(os.fstat(fd)) != _stable(before):
            raise ValueError('local Task projection changed during read')
    finally:
        os.close(fd)
    try:
        after = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError as error:
        raise ValueError('local Task projection disappeared during read') from error
    if _stable(after) != _stable(before):
        raise ValueError('local Task projection inode changed during read')
    return raw, dict(_stamp(before), sha256=hashlib.sha256(raw).hexdigest())


def read(state, relative):
    with parent(state, relative) as directory:
        raw, image = read_at(directory, Path(relative).name)
    return raw, None if image is None else dict(path=relative, **image)


def capture(state, relative):
    """Caller holds shared claim mutex; absent files provide no future rights."""
    return read(state, relative)[1]


def capture_packet(state, row):
    """NEW reserve write hook only; never use to migrate unregistered old bytes."""
    if (records.task(state, row['task_code']) != row or
            row.get('effect_protocol') != 'task-publication-v1'):
        raise ValueError('packet capture needs actual modern canonical Task')
    if row.get('packet_projection') is None and (row.get('phase') != 'reserved' or row.get('pr') is not None or row.get('run') or row.get('projections')):
        raise ValueError('uncaptured old Task packet requires reconciliation, not adoption')
    relative = 'task-leases/' + records.sid(row['task_code']) + '.md'
    raw, value = read(state, relative)
    if raw is None or raw != row['packet'].encode():
        raise ValueError('canonical Task packet projection is missing or changed')
    if row.get('packet_projection') is not None:
        validate(row['packet_projection'])
        if row['packet_projection'] != value:
            raise ValueError('canonical Task packet projection inode changed')
    return value


def packet(row):
    value = row.get('packet_projection')
    validate(value)
    if value['path'] != 'task-leases/' + records.sid(row['task_code']) + '.md' or value['sha256'] != records.packet(row):
        raise ValueError('canonical Task packet projection stamp differs')
    return value


def retire(state, values):
    """Preflight ALL local targets before deleting any; exact absence replays."""
    if not isinstance(values, list) or len(values) > MAX_TARGETS:
        raise ValueError('bounded local Task projection retirement required')
    expected = {}; opened = []
    with ExitStack() as stack:
        for value in values:
            image = validate(value)
            relative = value['path']
            if relative in expected:
                if expected[relative] != image:
                    raise ValueError('conflicting local Task projection stamps')
                continue
            expected[relative] = image
            directory = stack.enter_context(parent(state, relative))
            raw, actual = read_at(directory, Path(relative).name)
            if actual is not None and actual != image:
                raise ValueError('foreign or changed task projections retained: ' + relative)
            opened.append((relative, directory, image, raw is not None))
        retired = []
        for relative, directory, image, present in opened:
            # All actual writers share the claim mutex. Recheck the complete
            # preimage at this held parent FD immediately before unlink.
            raw, actual = read_at(directory, Path(relative).name)
            if actual is None:
                continue
            if not present or actual != image:
                raise ValueError('foreign or changed task projections retained: ' + relative)
            os.unlink(Path(relative).name, dir_fd=directory)
            os.fsync(directory)
            retired.append(relative)
        return retired


def retire_packet(state, row):
    """CAS only; caller must separately prove release/drain and hold mutex."""
    if records.task(state, row['task_code']) != row or row.get('effect_protocol') != 'task-publication-v1':
        raise ValueError('packet retirement lost actual modern Task')
    return retire(state, [packet(row)])
