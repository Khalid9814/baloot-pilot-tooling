"""Enqueue stable terminal occurrences into PR78's existing channel journal.

This module never invokes a transport. A frozen occurrence uses import_raw's
stable source receipt, including archived events and unknown channel outcomes.
"""
import json
import os
from . import accounting as a

GOAL = 1000  # The existing Baloot experiment policy in sup/baloot/runtime.sh.


def receipt(store, source, raw):
    """Return the actual existing import receipt, never an invented ACK."""
    from watchdog_parts.notification_delivery import read, sha
    value = json.loads(read(store.root/'imports'/(source+'.done')))
    if (value.get('source') != source or value.get('sha256') != sha(raw) or
            not isinstance(value.get('events'), list) or not value['events']):
        raise ValueError('terminal notification import receipt differs')
    for event_id in value['events']:
        store.event(event_id)  # Validates retained event/history identity.
    return value


def frozen(state, name, identity, message):
    """Publication bytes persist before import; later count changes cannot edit them."""
    from watchdog_parts.notification_source import encode_source
    from watchdog_parts.notification_delivery import sha
    row = a.load(state, name)
    if row is None:
        row = dict(schema='task-terminal-notification/v1', identity=identity,
                   source=a.digest(identity), message=message, message_sha256=sha(message.encode()))
        a.store(state, name, row)
    if (row.get('schema') != 'task-terminal-notification/v1' or
            row.get('identity') != identity or row.get('source') != a.digest(identity) or
            not isinstance(row.get('message'), str) or row.get('message_sha256') != sha(row['message'].encode())):
        raise ValueError('terminal notification occurrence identity differs')
    return row, encode_source([row['message']])


def emit(state, event, counted, *, goal=GOAL):
    """Call after accounting.commit even on replay (accounted=False).

    Returned receipts are watchdog/delivery/imports/<source>.done records.
    Missing/held/noneligible accounting emits nothing. Channel records are read
    only; confirmed, disabled and reserved/unknown receipts remain untouched.
    """
    if os.environ.get('BALOOT2_SHADOW', '1') != '0':
        return dict(status='shadow', receipts=[])
    if (counted.get('status') != 'ok' or counted.get('physical_id') is None or
            type(counted.get('count')) is not int):
        return dict(status='skipped', reason='no known eligible physical merge', receipts=[])
    if type(goal) is not int or goal <= 0: raise ValueError('invalid experiment goal')
    state = a.state_root(state)
    if state.name != 'baloot-state': raise ValueError('notification state routing differs')
    with a.mutex(state):
        identity = a.canonical(state, event)
        if identity['terminal'] != 'merged':
            return dict(status='skipped', reason='closed without merge', receipts=[])
        physical = {k: identity[k] for k in ('repo', 'pr', 'merge_sha')}
        physical_id = a.digest(physical)
        if counted['physical_id'] != physical_id: raise ValueError('notification physical ID differs')
        value = a.load(state, '.task-close/accounting.json')
        if value is None: raise ValueError('notification needs durable accounting')
        value = a.ledger(state); charge = value['merges'].get(physical_id)
        if (charge is None or charge['physical'] != physical or charge['event_id'] != event['id'] or
                any(charge['task'].get(k) != identity.get(k) for k in a.TASK_FIELDS) or
                not value['baseline'] < counted['count'] <= value['baseline']+len(value['merges'])):
            raise ValueError('notification does not match durable eligible accounting')
        merge_identity = dict(kind='task-merge-notification/v1', physical_id=physical_id)
        merge = frozen(state, '.task-close/notifications/'+physical_id+'.json', merge_identity,
                       f"✅ اندمج PR #{identity['pr']} ({counted['count']}/{goal})")
        publications = [merge]
        if counted['count'] >= goal:
            # One experiment-goal occurrence, independent of the event that first
            # observes it. This is semantic identity, not permanent body dedup.
            goal_identity = dict(kind='task-goal-notification/v1', repo=identity['repo'], goal=goal,
                                 baseline=a.digest({k: value[k] for k in ('baseline', 'baseline_source')}))
            key = a.digest(goal_identity)
            publications.append(frozen(state, '.task-close/notifications/goals/'+key+'.json',
                                       goal_identity, f'🏁 اكتملت التجربة: {goal} PRs اندمجت'))
    # Never hold the claim mutex while taking the notification source mutex.
    from watchdog_parts.notification_delivery import Delivery, locked
    from watchdog_parts.notification_publication import recover_locked
    store = Delivery(state.parent)
    if store.w != state/'watchdog': raise ValueError('notification journal target differs')
    receipts = []
    with locked(store.w/'.notification-source.lock'):
        recover_locked(store.w)
        for publication, raw in publications:
            source = publication['source']; store.import_raw(source, raw)
            imported = receipt(store, source, raw)
            receipts.append(dict(source=source, receipt=imported,
                                 path=str(store.root/'imports'/(source+'.done')),
                                 channels={eid: {channel: store.channel(eid, channel)
                                                for channel in store.event(eid)['channels']}
                                           for eid in imported['events']}))
    return dict(status='enqueued', physical_id=physical_id, receipts=receipts)
