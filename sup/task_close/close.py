"""Idempotent central reconciliation of an exactly observed terminal Task PR."""
# LIBRARY_ADMISSION: locking | Python 3.12 fcntl | records.locked | stdlib docs read 2026-11-25 | close.py
# LIBRARY_ADMISSION: transport | project helpers | identity.observe+git | module docs read 2026-11-25 | close.py
import hashlib
import json
import os
from pathlib import Path
import time

from plan_evidence import TASKS
from plan_locks import Locks
from . import identity, records, source_profiles


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def _event_id(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _paths(state, code, generation, key):
    stem = records.sid(code) + '-' + generation
    return (
        records.member(state, '.task-close/by-task/' + stem + '.json'),
        records.event_path(state, key),
        records.journal_path(state, key),
    )


def _same_task(row, identity_value):
    return (row.get('task_code') == identity_value['task_code'] and
            row.get('generation') == identity_value['generation'] and
            records.packet(row) == identity_value['packet_sha256'] and
            row.get('branch') == identity_value['branch'] and
            row.get('pr') in (None, identity_value['pr']))


def _lock_root():
    return Path(os.environ.get('PILOT_EVIDENCE_TASKS', str(TASKS))) / 'locks'


def _sync_lock_root(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _sync_projection_root(root):
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _release_locks(code, number, admission):
    root = _lock_root()
    locks = Locks(root, time.time(), [], lambda _: 'OPEN', lambda _: True)
    with locks.transaction():
        inventory = locks.records()
        same_slice = [(path, row) for path, row in inventory if row['slice_id'] == code]
        candidates = [(path, row) for path, row in same_slice if row['pr'] == number]
        unbound = [(path, row) for path, row in same_slice if row['pr'] is None]
        if unbound:
            raise ValueError('unbound Task lock holds custody; existing recovery required')
        if admission.get('kind') != 'retained-task-creation-v1':
            if candidates:
                raise ValueError('agreement-admitted Task lock requires existing recovery')
            _sync_lock_root(root)
            return
        if any(row['pr'] != number for _, row in same_slice):
            raise ValueError('foreign Task lock holds custody; existing recovery required')
        for path, _ in candidates:
            path.with_suffix('.reminder').unlink(missing_ok=True)
            path.unlink(missing_ok=True)
        # Retry also syncs the directory if a previous run died after unlink.
        _sync_lock_root(root)


def _require_publications_complete(state, code, generation):
    root = records.member(state, 'task-publications/' + generation)
    if not root.exists():
        return
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Task GO publication inventory unavailable; custody retained')
    for path in sorted(root.glob('*.json')):
        reservation = records.load(path)
        publication_id = path.stem
        if (not isinstance(reservation, dict) or reservation.get('task_code') != code or
                reservation.get('generation') != generation or
                reservation.get('publication_id') != publication_id):
            raise ValueError('Task GO publication identity differs; custody retained')
        if reservation.get('phase') == 'expired':
            continue
        completion_path = records.member(
            state, '.task-close/worker-completions/' + publication_id + '.json')
        completion = records.load(completion_path)
        if (reservation.get('phase') != 'completed' or
                not isinstance(completion, dict) or
                completion.get('schema') != 'worker-task-completion/v1' or
                completion.get('publication_id') != publication_id or
                completion.get('task_code') != code or
                completion.get('generation') != generation):
            raise ValueError('Task GO publication outstanding; custody retained')


def _resume(state, event_row, journal, wake, admission):
    identity_value = event_row['identity']
    code = identity_value['task_code']
    generation = identity_value['generation']
    key = event_row['id']
    _, _, journal_path = _paths(state, code, generation, key)
    row = records.task(state, code)
    if not _same_task(row, identity_value):
        raise ValueError('terminal Task generation differs; custody retained')
    source_profiles.load(state, row)
    outcome = dict(schema='task-terminal-outcome/v1', event_id=key,
                   identity=identity_value, source_profile_ref=row['source_profile_ref'])
    if 'task' not in journal['steps']:
        terminal = dict(row, phase='terminal', terminal=True, terminal_event=key,
                        terminal_state=identity_value['terminal'],
                        terminal_merge_sha=identity_value['merge_sha'])
        records.save(records.member(state, 'task-leases/' + code + '.json'), terminal)
        journal['steps'].append('task')
        records.save(journal_path, journal)
        row = terminal
    elif row.get('terminal_event') != key or row.get('phase') != 'terminal':
        raise ValueError('terminal Task transition receipt differs; custody retained')
    if 'projection' not in journal['steps']:
        projection = records.member(state, 'task-leases/' + code + '.md')
        if projection.exists():
            if projection.read_text() != row['packet']:
                raise ValueError('bound Task claim projection differs; custody retained')
            projection.unlink()
        # A retry must sync even if the unlink survived but the receipt did not.
        _sync_projection_root(projection.parent)
        journal['steps'].append('projection')
        records.save(journal_path, journal)
    if 'locks' not in journal['steps']:
        # Locks.transaction may wait up to 2 seconds while the Task mutex is held;
        # timeout refusal is fail-closed, so custody remains for retry/recovery.
        _release_locks(code, identity_value['pr'], admission)
        journal['steps'].append('locks')
        records.save(journal_path, journal)
    if 'completion' not in journal['steps']:
        completion = records.member(state, '.task-close/completions/' + key + '.json')
        prior = records.load(completion)
        if prior is not None and prior != outcome:
            raise ValueError('immutable terminal completion differs')
        if prior is None:
            records.save(completion, outcome)
        journal['steps'].append('completion')
        records.save(journal_path, journal)
    if 'wake' not in journal['steps']:
        if not callable(wake):
            raise ValueError('terminal selection wake callback required; custody retained')
        wake(key)
        journal['steps'].append('wake')
        records.save(journal_path, journal)
    return outcome


def _reconcile_observed(state, pr, observed, wake, allow_zero=False):
    """Run the durable close journal for one uniquely selected lease."""
    with records.locked(state):
        matches = []
        provider = observed['pr']
        for path in (Path(state) / 'task-leases').glob('*.json'):
            row = records.load(path)
            if (isinstance(row, dict) and
                    (row.get('pr') == pr or row.get('branch') == provider['head']['ref'])):
                matches.append(row)
        if not matches and allow_zero:
            return None
        if len(matches) != 1:
            raise ValueError('exact retained terminal Task binding required')
        first = matches[0]
        key_hint = records.load(records.member(
            state, '.task-close/by-task/' + records.sid(first['task_code']) + '-' +
            first['generation'] + '.json'))
        if key_hint is None:
            row = records.current(state, first['task_code'], first['generation'])
        else:
            row = records.task(state, first['task_code'])
        admission = identity.binding(state, row, observed)
        identity_value = identity.identify(state, row, observed)
        key = _event_id(identity_value)
        barrier, event_path, journal_path = _paths(
            state, row['task_code'], row['generation'], key)
        if barrier.exists():
            saved_barrier = records.load(barrier)
            if saved_barrier != {'event_id': key, 'identity': identity_value}:
                raise ValueError('immutable terminal event differs')
            event_row = records.event(state, key)
            journal = records.load(journal_path)
            if not isinstance(journal, dict) or journal.get('event_id') != key:
                raise ValueError('terminal close journal unavailable; custody retained')
            _require_publications_complete(state, row['task_code'], row['generation'])
        else:
            if row.get('source_profile_ref') is None:
                raise ValueError('immutable Task source profile reference required')
            source_profiles.load(state, row)
            _require_publications_complete(state, row['task_code'], row['generation'])
            event_row = dict(schema='task-terminal-event/v1', id=key,
                             identity=identity_value,
                             source_profile_ref=row['source_profile_ref'])
            existing = records.load(event_path)
            if existing is not None and existing != event_row:
                raise ValueError('immutable terminal event differs')
            if existing is None:
                records.save(event_path, event_row)
            journal = dict(event_id=key, steps=[])
            records.save(journal_path, journal)
            records.save(barrier, {'event_id': key, 'identity': identity_value})
        return _resume(state, event_row, journal, wake, admission)


def _observe(repo, pr):
    if type(pr) is not int or pr <= 0:
        raise ValueError('positive terminal PR number required')
    try:
        return identity.observe(repo, pr)
    except Exception as exc:
        raise ValueError('terminal remote observation uncertain; custody retained') from exc


def _require_central_host():
    host = os.environ.get('BALOOT_HOST') or 'khalidWorks'
    if host == 'khalidWorks':
        return
    if host == 'sknana':
        raise ValueError('Task close requires khalidWorks; sknana worker refused')
    raise ValueError('Task close requires khalidWorks; unsupported worker host refused')


def reconcile(state, repo, pr, wake=None):
    """Close a Task only after exact provider/Git observation and durable replay checks."""
    _require_central_host()
    observed = _observe(repo, pr)
    return _reconcile_observed(state, pr, observed, wake)


def reconcile_for_merge(state, repo, pr, wake=None):
    """Close the unique Task lease associated with a freshly confirmed merge."""
    _require_central_host()
    observed = _observe(repo, pr)
    if observed.get('terminal') != 'merged':
        raise ValueError('exact merged terminal observation required')
    return _reconcile_observed(state, pr, observed, wake, allow_zero=True)
