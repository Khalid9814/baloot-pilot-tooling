"""Idempotent central reconciliation of an exactly observed terminal Task PR."""
import hashlib
import json
from pathlib import Path
import time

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


def _resume(state, event_row, journal, wake):
    identity_value = event_row['identity']
    code, generation, key = (identity_value['task_code'], identity_value['generation'],
                             event_row['id'])
    barrier, _, journal_path = _paths(state, code, generation, key)
    row = records.task(state, code)
    if not _same_task(row, identity_value):
        raise ValueError('terminal Task generation differs; custody retained')
    source_profiles.load(state, row)
    outcome = dict(schema='task-terminal-outcome/v1', event_id=key,
                   identity=identity_value, source_profile_ref=row['source_profile_ref'])
    if 'task' not in journal['steps']:
        terminal = dict(row, phase='terminal', terminal=True, terminal_event=key,
                        terminal_state=identity_value['terminal'], terminal_merge_sha=identity_value['merge_sha'])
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
            fd = __import__('os').open(projection.parent, __import__('os').O_RDONLY | __import__('os').O_DIRECTORY)
            try:
                __import__('os').fsync(fd)
            finally:
                __import__('os').close(fd)
        journal['steps'].append('projection')
        records.save(journal_path, journal)
    if 'locks' not in journal['steps']:
        from plan_locks import Locks
        lock_dir = Path(state) / 'locks'
        if lock_dir.exists():
            locks = Locks(lock_dir, time.time(), [], lambda _: 'OPEN', lambda _: True)
            owned = [record for _, record in locks.records()
                     if record['slice_id'] == code and record['pr'] == identity_value['pr']]
            if owned:
                raise ValueError('task-generation lock recovery unavailable; custody retained')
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


def reconcile(state, repo, pr, wake=None):
    """Close a Task only after exact provider/Git observation and durable replay checks."""
    if type(pr) is not int or pr <= 0:
        raise ValueError('positive terminal PR number required')
    try:
        observed = identity.observe(repo, pr)
    except Exception as exc:
        raise ValueError('terminal remote observation uncertain; custody retained') from exc
    with records.locked(state):
        # A task code is learned from the canonical admission records, not from
        # the provider response. Only the matching bound task may proceed.
        matches = []
        provider = observed['pr']
        for path in (Path(state) / 'task-leases').glob('*.json'):
            row = records.load(path)
            if (isinstance(row, dict) and
                    (row.get('pr') == pr or row.get('branch') == provider['head']['ref'])):
                matches.append(row)
        if len(matches) != 1:
            raise ValueError('exact retained terminal Task binding required')
        first = matches[0]
        key_hint = records.load(records.member(
            state, '.task-close/by-task/' + records.sid(first['task_code']) + '-' + first['generation'] + '.json'))
        if key_hint is None:
            row = records.current(state, first['task_code'], first['generation'])
        else:
            row = records.task(state, first['task_code'])
        identity_value = identity.identify(state, row, observed)
        key = _event_id(identity_value)
        barrier, event_path, journal_path = _paths(state, row['task_code'], row['generation'], key)
        if barrier.exists():
            saved_barrier = records.load(barrier)
            if saved_barrier != {'event_id': key, 'identity': identity_value}:
                raise ValueError('immutable terminal event differs')
            event_row = records.event(state, key)
            journal = records.load(journal_path)
            if not isinstance(journal, dict) or journal.get('event_id') != key:
                raise ValueError('terminal close journal unavailable; custody retained')
        else:
            if row.get('source_profile_ref') is None:
                raise ValueError('immutable Task source profile reference required')
            source_profiles.load(state, row)
            event_row = dict(schema='task-terminal-event/v1', id=key, identity=identity_value,
                             source_profile_ref=row['source_profile_ref'])
            existing = records.load(event_path)
            if existing is not None and existing != event_row:
                raise ValueError('immutable terminal event differs')
            if existing is None:
                records.save(event_path, event_row)
            journal = dict(event_id=key, steps=[])
            records.save(journal_path, journal)
            records.save(barrier, {'event_id': key, 'identity': identity_value})
        return _resume(state, event_row, journal, wake)
