"""Central-only task identity checks for exact lock binding and retirement.

These readers never acquire the claim mutex. Closing is already durable before
chooser locking; the close engine owns publisher census and the monotonic fence.
"""
import hashlib
import json
import re
from pathlib import Path

from repair_lifecycle.records import digest, read
from state_generation import checked_member, state_root

REPO = 'Khalid9814/baloot-platform'


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _hex(value, size):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{'+str(size)+'}', value) is not None


def _record(root, relative):
    path = checked_member(root, root / relative, 'task lock authority')
    raw = read(path)
    _require(raw is not None, 'lock-authority-missing: ' + relative)
    row = json.loads(raw)
    _require(isinstance(row, dict), 'lock-authority-invalid: ' + relative)
    return row


def task(root, sid):
    _require(isinstance(sid, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*', sid),
             'lock-task-invalid')
    row = _record(root, 'task-leases/' + sid + '.json')
    _require(row.get('task_code') == sid and isinstance(row.get('packet'), str),
             'lock-task-identity-conflict')
    return row


def acquiring(state, sid):
    root = state_root(state)
    _require(isinstance(sid, str) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*', sid),
             'lock-task-invalid')
    path = checked_member(root, root / 'task-leases' / (sid + '.json'), 'lock acquisition task')
    raw = read(path)
    if raw is None:
        return  # chooser reserves locks before the first canonical task lease
    lease = task(root, sid)
    _require(lease.get('phase') not in ('closing', 'terminal-held') and not lease.get('terminal_event') and not lease.get('terminal'),
             'lock-acquisition-terminal-generation')


def binding(state, sid, pr, generation, packet_sha256, expected_rows):
    """Requests are checked against the supervisor's actual current task lease."""
    root = state_root(state)
    _require(_hex(generation, 32) and _hex(packet_sha256, 64), 'lock-binding-invalid')
    _require(type(pr) is int and pr > 0, 'lock-binding-invalid-pr')
    lease = task(root, sid)
    _require(lease.get('generation') == generation and
             hashlib.sha256(lease['packet'].encode()).hexdigest() == packet_sha256 and
             lease.get('pr') == pr, 'lock-binding-task-conflict')
    _require(lease.get('phase') in ('reserved', 'branching', 'bound', 'recovery-required') and
             not lease.get('terminal_event') and not lease.get('terminal'),
             'lock-binding-terminal-or-inactive')
    retained = lease.get('lock_rows')
    _require(isinstance(retained, list) and isinstance(expected_rows, list),
             'lock-binding-central-snapshot-required')
    _require(all(isinstance(row, dict) for row in retained), 'lock-binding-central-snapshot-invalid')
    bound = [dict(row, pr=pr, task_generation=generation, packet_sha256=packet_sha256) for row in retained]
    order = lambda rows: sorted(rows, key=lambda row: row.get('path', ''))
    _require(all(isinstance(row, dict) for row in expected_rows) and
             (order(expected_rows) == order(retained) or order(expected_rows) == order(bound)),
             'lock-binding-central-snapshot-conflict')
    return root, lease


def terminal(state, event):
    """Authenticate a retained closing event, drain receipt and canonical lease.

    No caller-supplied boolean, provider status, task title or creator liveness
    can establish authority. The core publishes these records under claim mutex.
    """
    root = state_root(state)
    event_id = event.get('id') if isinstance(event, dict) else event
    _require(_hex(event_id, 64), 'lock-terminal-event-invalid')
    saved = _record(root, '.task-close/events/' + event_id + '.json')
    _require(not isinstance(event, dict) or saved == event, 'lock-terminal-event-conflict')
    identity = saved.get('identity')
    _require(saved.get('schema') == 'task-terminal-event/v1' and saved.get('id') == event_id and
             isinstance(identity, dict) and digest(identity) == event_id,
             'lock-terminal-event-identity-invalid')
    _require(identity.get('repo') == REPO and identity.get('base_repo') == REPO and
             identity.get('base_ref') == 'main' and identity.get('terminal') in ('merged', 'closed') and
             _hex(identity.get('generation'), 32) and _hex(identity.get('packet_sha256'), 64) and
             _hex(identity.get('head'), 40) and isinstance(identity.get('branch'), str) and identity['branch'] and
             type(identity.get('pr')) is int and identity['pr'] > 0 and
             (_hex(identity.get('merge_sha'), 40) if identity['terminal'] == 'merged' else identity.get('merge_sha') is None),
             'lock-terminal-proof-invalid')
    sid = identity.get('task_code')
    lease = task(root, sid)
    before = saved.get('task_before')
    _require(isinstance(before, dict) and before.get('task_code') == sid and
             before.get('generation') == identity['generation'] and
             isinstance(before.get('packet'), str) and
             hashlib.sha256(before['packet'].encode()).hexdigest() == identity['packet_sha256'],
             'lock-terminal-origin-conflict')
    _require(lease.get('generation') == identity['generation'] and
             hashlib.sha256(lease['packet'].encode()).hexdigest() == identity['packet_sha256'] and
             lease.get('pr') == identity['pr'] and lease.get('branch') == identity['branch'] and
             lease.get('lock_rows', []) == before.get('lock_rows', []) and
             lease.get('terminal_event') == event_id and lease.get('phase') in ('closing', 'released') and
             (lease.get('phase') != 'released' or lease.get('terminal') == identity['terminal']),
             'lock-terminal-task-conflict')
    journal = _record(root, '.task-close/journals/' + event_id + '.json')
    drain = journal.get('drain')
    _require(journal.get('schema') == 'task-terminal-close/v1' and journal.get('event_id') == event_id and
             journal.get('phase') in ('closing', 'projections-retired', 'locks-retired', 'accounted', 'closed') and
             isinstance(drain, dict) and drain.get('schema') == 'task-publisher-drain/v1' and
             drain.get('task_code') == sid and drain.get('generation') == identity['generation'] and
             drain.get('packet_sha256') == identity['packet_sha256'] and
             _hex(drain.get('registry_sha256'), 64) and isinstance(drain.get('receipts'), list),
             'lock-terminal-publisher-drain-required')
    return root, saved


def matches(row, event):
    identity = event['identity']
    retained = event.get('task_before', {}).get('lock_rows')
    if not isinstance(retained, list):
        return False
    owned = [dict(before, pr=identity['pr'], task_generation=identity['generation'],
                  packet_sha256=identity['packet_sha256']) for before in retained if isinstance(before, dict)]
    # A real create can merge before lock binding finishes. The immutable
    # supervisor admission still owns that exact unbound UUID/preimage; neither
    # the Task name nor provider/title observation can substitute another UUID.
    original = (row in retained and row.get('pr') is None and row.get('task_generation') is None and
                row.get('packet_sha256') is None and _hex(row.get('lock_generation'),32))
    bound = (row in owned and row.get('task_generation') == identity['generation'] and
             row.get('packet_sha256') == identity['packet_sha256'] and row.get('pr') == identity['pr'])
    return row.get('slice_id') == identity['task_code'] and (original or bound)


def retire_exact(directory, event, expected_rows, *, state):
    """Public entry used by close after releasing its claim mutex."""
    import time
    from plan_locks import Locks
    return Locks(Path(directory), time.time(), [], lambda _: None, lambda _: True).retire_exact(
        event, expected_rows, state=state)
