"""Bounded regular-file records and exact process-lease identity."""
import hashlib
import json
import math
import os
import re
import stat
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read(path, limit=4 * 1024 * 1024, *, missing=None):
    path = Path(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return missing
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
            raise ValueError('regular bounded repair record required: ' + path.name)
        parts = []; size = 0
        while True:
            chunk = os.read(fd, min(65536, limit + 1 - size))
            if not chunk: break
            parts.append(chunk); size += len(chunk)
            if size > limit: raise ValueError('repair record exceeds byte limit')
        after = os.fstat(fd)
        if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('repair record changed during read')
        return b''.join(parts)
    finally:
        os.close(fd)


def lease_identity(state, pr, lease):
    if (not isinstance(lease, dict) or lease.get('host') not in ('khalidWorks', 'sknana') or
            type(lease.get('pid')) is not int or lease['pid'] <= 0 or
            not re.fullmatch('[0-9a-f]{32}', lease.get('generation', ''))):
        raise ValueError('central repair lease is required')
    directory = Path(state) / f'claimlock-{pr}'
    if directory.is_symlink() or not directory.is_dir(): raise ValueError('regular claim directory required')
    holder = read(directory / 'holder', 512)
    generation = read(directory / 'generation', 128)
    if (holder is None or holder.decode().strip() != f"{lease['host']} {lease['pid']}" or
            generation is None or generation.decode().strip() != lease['generation']):
        raise ValueError('stale central repair lease')
    identity = json.loads(read(directory / 'identity.json', 4096) or b'null')
    if (not isinstance(identity, dict) or identity.get('pid') != lease['pid'] or
            not isinstance(identity.get('boot'), str) or not identity['boot'] or
            type(identity.get('created')) not in (int, float) or
            not math.isfinite(identity['created']) or identity['created'] <= 0):
        raise ValueError('claim process identity is unavailable')
    # observed is census freshness metadata; boot/create identify the process.
    return dict(host=lease['host'], generation=lease['generation'],
                identity={key: identity[key] for key in ('pid', 'boot', 'created')})


def legacy_count(state, pr):
    raw = read(Path(state) / f'fixcount-{pr}', 64)
    if raw is None: return 0
    if not re.fullmatch(rb'[0-9]{1,10}\n?', raw): raise ValueError('invalid legacy fix counter')
    value = int(raw)
    if value > 2147483647: raise ValueError('legacy counter exceeds supported range')
    return value


def legacy_inventory(state, pr):
    result = {}
    for name in (f'fixcount-{pr}', f'pr-lifecycle-{pr}.json'):
        raw = read(Path(state) / name)
        result[name] = None if raw is None else hashlib.sha256(raw).hexdigest()
    return result


REPAIR_PROTOCOL = 'repair-rounds/v1'


def repair_protocol(state, pr, lease):
    """Version negotiation bound to this central claim, never a grant or charge."""
    identity = lease_identity(state, pr, lease)
    record = json.loads(read(Path(state)/f'claimlock-{pr}'/'repair-protocol.json', 4096) or b'null')
    if record != dict(protocol=REPAIR_PROTOCOL, lease=identity):
        raise ValueError('repair accounting protocol upgrade required for this exact claim')
    return identity
