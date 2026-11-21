"""Durable producer and fail-closed reader for central I3 dispositions."""

import hashlib
import json
import os
import stat
import sys
from pathlib import Path

try:
    from repair_projection import digest
    from disposition.record import SCHEMA, validate_disposition
except ModuleNotFoundError:
    from sup.repair_projection import digest
    from sup.disposition.record import SCHEMA, validate_disposition


def disposition_path(state, pr):
    return Path(state) / f'.disposition-{pr}.json'


def _read(path):
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError('bounded regular disposition required')
        raw = os.read(fd, 65537)
        if len(raw) > 65536:
            raise ValueError('disposition exceeds limit')
        return json.loads(raw)
    finally:
        os.close(fd)


def _binding(state, pr, release):
    incident_id = release.get('escalation_sha256')
    generation = release.get('release_generation')
    if not isinstance(incident_id, str) or not isinstance(generation, str):
        raise ValueError('release custody incomplete')
    if release.get('phase') not in ('completed', 'unrelated'):
        raise ValueError('release is not terminal')
    next_state = 'needs-fix'
    resolution_id = digest((incident_id, pr, release.get('head_sha', generation),
                            next_state, release['phase']))
    return incident_id, resolution_id, generation, next_state


def write_disposition(state, pr, release):
    incident, resolution, generation, next_state = _binding(state, pr, release)
    record = dict(schema=SCHEMA, incident_id=incident, resolution_id=resolution,
                  tooling_generation=generation, next_state=next_state,
                  completion='completed')
    validate_disposition(record, incident_id=incident, resolution_id=resolution,
                         tooling_generation=generation, next_state=next_state)
    path = disposition_path(state, pr)
    if path.is_symlink():
        raise ValueError('symlink disposition destination')
    try:
        from pr_lifecycle import save
    except ModuleNotFoundError:
        from sup.pr_lifecycle import save
    save(path, record, durable=True)


def check_i3(state, pr):
    """Return valid, legacy, or refuse; never follow disposition symlinks."""
    try:
        from pr_lifecycle import release_record
    except ModuleNotFoundError:
        from sup.pr_lifecycle import release_record
    state = Path(state)
    release = release_record(state, pr)
    handled = list(state.glob(f'ESCALATE-{pr}.handled*'))
    if not release:
        return 'legacy' if handled else 'refuse'
    if release.get('phase') not in ('completed', 'unrelated'):
        return 'refuse'
    # Generation was already present in completed legacy releases. Only the
    # explicit marker establishes that typed disposition custody began.
    if 'disposition_custody' not in release:
        return 'legacy' if handled else 'refuse'
    if type(release['disposition_custody']) is not int or release['disposition_custody'] != 1:
        return 'refuse'
    incident, resolution, generation, next_state = _binding(state, pr, release)
    record = _read(disposition_path(state, pr))
    validate_disposition(record, incident_id=incident, resolution_id=resolution,
                         tooling_generation=generation, next_state=next_state)
    # A second open incident cannot be retired by this prior disposition.
    if any(p.exists() or p.is_symlink() for p in state.glob(f'ESCALATE-{pr}-*')
           if '.handled-' not in p.name):
        return 'refuse'
    return 'valid'


if __name__ == '__main__':
    try:
        print(check_i3(sys.argv[1], int(sys.argv[2])))
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        print('refuse')
