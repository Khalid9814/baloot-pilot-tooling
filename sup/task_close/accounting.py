"""Central merge eligibility and replayable exact-owner slot projections.

The merged scalar is a derived view. Only a typed slot intent persisted before
PUT can add a physical repository/PR/merge-SHA to the immutable baseline.
"""
import base64
import fcntl
import json
import os
import re
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if any(p.name == 'generations' for p in Path(__file__).resolve().parents):
        from landed_entry import fence
        fence(__file__)
from pr_lifecycle import save
from repair_lifecycle.records import digest, read
from state_generation import checked_member, state_root

MARKERS = ('current', 'fix', 'reviewed')
REPO = 'Khalid9814/baloot-platform'
TASK_FIELDS = {'task_code', 'generation', 'packet_sha256', 'branch'}


def member(state, name):
    return checked_member(state, state / name, 'task close accounting')


def load(state, name):
    raw = read(member(state, name))
    return None if raw is None else json.loads(raw)


def sync_directory(path):
    fd = os.open(path, os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def store(state, name, value, *, text=False):
    path = member(state, name); directory = state
    for part in path.parent.relative_to(state).parts:
        directory = directory / part
        if not directory.exists():
            directory.mkdir(); sync_directory(directory.parent)
    save(path, value, text=text, durable=True)


@contextmanager
def mutex(state, locked=False):
    if os.environ.get('BALOOT2_SHADOW', '1') != '0':
        raise ValueError('shadow-mode: no accounting or slot mutation')
    if locked:
        yield
    else:
        with member(state, '.claimlock.mutex').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield


def encoded(state, name):
    raw = read(member(state, name))
    return None if raw is None else base64.b64encode(raw).decode()


def scalar(state):
    raw = read(member(state, 'merged'), 64)
    if raw is None: return 0
    if not re.fullmatch(rb'[0-9]{1,10}\n?', raw): raise ValueError('invalid merged scalar')
    return int(raw)


def ledger(state):
    value = load(state, '.task-close/accounting.json')
    if value is None:
        # A surviving legacy current might already have charged this scalar.
        # Neither +1 nor an invented zero can resolve that crash window.
        if read(member(state, 'current')) is not None:
            raise ValueError('accounting-reconciliation-required: legacy current and scalar')
        value = dict(schema='task-merge-accounting/v1', baseline=scalar(state),
                     baseline_source=dict(merged=encoded(state, 'merged'), current=None), merges={})
        store(state, '.task-close/accounting.json', value)
    if (value.get('schema') != 'task-merge-accounting/v1' or
            type(value.get('baseline')) is not int or value['baseline'] < 0 or
            not isinstance(value.get('merges'), dict)):
        raise ValueError('accounting-reconciliation-required: invalid ledger')
    for key, row in value['merges'].items():
        physical = row['physical']
        if (key != digest(physical) or set(physical) != {'repo', 'pr', 'merge_sha'} or
                physical['repo'] != REPO or type(physical['pr']) is not int or physical['pr'] <= 0 or
                not re.fullmatch('[0-9a-f]{40}', physical['merge_sha']) or
                set(row['task']) != TASK_FIELDS or not re.fullmatch('[0-9a-f]{64}', row['event_id'])):
            raise ValueError('accounting-reconciliation-required: invalid physical merge')
    return value


def count(state):
    state = state_root(state)
    with mutex(state):
        active = load(state, '.task-close/current-slot.json')
        if active:
            slot = load(state, '.task-close/slots/'+active['generation']+'.json')
            settle(state, slot)
        value = ledger(state); total = value['baseline'] + len(value['merges'])
        store(state, 'merged', str(total) + '\n', text=True)
        return dict(status='ok', count=total)


def settle(state, slot):
    pending = slot.get('pending')
    if pending:
        name, before, after = (pending[k] for k in ('name', 'before', 'after'))
        if name not in MARKERS: raise ValueError('invalid slot marker intent')
        if any(encoded(state, n) != slot['markers'][n] for n in MARKERS if n != name):
            raise ValueError('slot-conflict: another marker changed during replay')
        actual = encoded(state, name)
        if actual != after:
            if actual != before: raise ValueError('slot-conflict: marker changed: ' + name)
            if after is None:
                member(state, name).unlink(missing_ok=True)
            else:
                store(state, name, base64.b64decode(after, validate=True).decode(), text=True)
        # Replay reestablishes directory durability even after an unlink crash.
        sync_directory(state)
        slot['markers'][name] = after; slot['pending'] = None
        store(state, '.task-close/slots/' + slot['generation'] + '.json', slot)
    return slot


def slot_current(state, pr, generation):
    if not re.fullmatch(r'[0-9a-f]{32}', generation or ''):
        raise ValueError('slot-reconciliation-required: missing typed generation')
    slot = load(state, '.task-close/slots/' + generation + '.json')
    if (not isinstance(slot, dict) or slot.get('schema') != 'task-merge-slot/v1' or
            slot.get('generation') != generation or slot.get('pr') != int(pr)):
        raise ValueError('slot-conflict: slot identity differs')
    active = load(state, '.task-close/current-slot.json')
    if active != dict(generation=generation): raise ValueError('slot-conflict: newer slot')
    return settle(state, slot)


def mutate(state, slot, name, after):
    if slot['phase'] not in ('active', 'retiring'): raise ValueError('slot already retired')
    before = slot['markers'][name]
    if any(encoded(state, n) != slot['markers'][n] for n in MARKERS):
        raise ValueError('slot-conflict: marker changed before mutation')
    slot['pending'] = dict(name=name, before=before, after=after)
    store(state, '.task-close/slots/' + slot['generation'] + '.json', slot)
    settle(state, slot)


def admit(state, pr, run, repo, branch, head):
    state = state_root(state)
    if (repo != REPO or not re.fullmatch('[0-9a-f]{40}', head) or
            not re.fullmatch(r'[1-9][0-9]*', str(pr)) or not run or '\n' in run):
        raise ValueError('invalid slot identity')
    with mutex(state):
        ledger(state)
        if any(encoded(state, n) is not None for n in MARKERS):
            raise ValueError('slot-reconciliation-required: existing markers have no new owner')
        old = load(state, '.task-close/current-slot.json')
        if old is not None:
            prior = load(state, '.task-close/slots/' + old['generation'] + '.json')
            prior = slot_current(state, prior['pr'], old['generation'])
            if prior['phase'] != 'retired': raise ValueError('slot occupied')
        generation = uuid.uuid4().hex
        slot = dict(schema='task-merge-slot/v1', generation=generation, pr=int(pr),
                    run=run, repo=repo, branch=branch, head=head, phase='active',
                    task=task_binding(state, pr, branch),
                    markers={n: None for n in MARKERS}, pending=None)
        slot['pending'] = dict(name='current', before=None,
                               after=base64.b64encode(f'{pr} {run}\n'.encode()).decode())
        store(state, '.task-close/slots/' + generation + '.json', slot)
        store(state, '.task-close/current-slot.json', dict(generation=generation))
        settle(state, slot)
        return dict(status='ok', generation=generation)


def slot_status(state, pr, run=None):
    state = state_root(state)
    with mutex(state):
        active = load(state, '.task-close/current-slot.json')
        if active is None: raise ValueError('slot-reconciliation-required: no typed owner')
        slot = slot_current(state, pr, active['generation'])
        if slot['phase'] != 'active' or (run is not None and slot['run'] != run):
            raise ValueError('slot-conflict: run or phase differs')
        if any(encoded(state, n) != slot['markers'][n] for n in MARKERS): raise ValueError('slot marker changed')
        return dict(status='ok', generation=slot['generation'])


def marker(state, pr, generation, name, value=None):
    if name not in ('fix', 'reviewed'): raise ValueError('only typed auxiliary marker may change')
    state = state_root(state)
    with mutex(state):
        slot = slot_current(state, pr, generation)
        if slot['phase'] != 'active': raise ValueError('slot is closing')
        if task_binding(state, pr, slot['branch']) != slot['task']: raise ValueError('task generation changed')
        if name == 'reviewed' and value is not None:
            if not re.fullmatch('[0-9a-f]{40}', value): raise ValueError('invalid reviewed head')
            slot['head'] = value
        mutate(state, slot, name, None if value is None else base64.b64encode((value+'\n').encode()).decode())
        return dict(status='ok', generation=generation)


def retire_slot(state, pr, generation, *, locked=False, terminal=False):
    state = state_root(state)
    with mutex(state, locked):
        slot = slot_current(state, pr, generation)
        if slot['phase'] == 'retired': return dict(status='ok', retired=True)
        if not terminal and task_binding(state, pr, slot['branch']) != slot['task']:
            raise ValueError('task generation changed')
        if any(encoded(state, n) != slot['markers'][n] for n in MARKERS):
            raise ValueError('slot-conflict: marker changed before retirement')
        slot['phase'] = 'retiring'; store(state, '.task-close/slots/'+generation+'.json', slot)
        # Keep current until all auxiliary projections have been retired.
        for name in ('fix', 'reviewed', 'current'): mutate(state, slot, name, None)
        slot['phase'] = 'retired'; store(state, '.task-close/slots/'+generation+'.json', slot)
        return dict(status='ok', retired=True)


def intent_key(repo, pr, head):
    return digest(dict(repo=repo, pr=int(pr), head=head))


def task_binding(state, pr, branch):
    leases = []
    for path in sorted(member(state, 'task-leases').glob('*.json')):
        row = load(state, 'task-leases/' + path.name)
        if row.get('pr') == int(pr): leases.append(row)
    if len(leases) != 1: raise ValueError('slot needs one canonical task binding')
    row = leases[0]
    if row.get('phase') in ('closing', 'closed', 'released', 'recovered') or row.get('branch') != branch:
        raise ValueError('slot task custody differs')
    if (not re.fullmatch('[0-9a-f]{32}', row.get('generation', '')) or
            not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', row.get('task_code', '')) or
            not isinstance(row.get('packet'), str)):
        raise ValueError('invalid canonical task generation or packet')
    import hashlib
    return dict(task_code=row['task_code'], generation=row['generation'],
                packet_sha256=hashlib.sha256(row['packet'].encode()).hexdigest(), branch=row['branch'])


def merge_intent(state, pr, generation, head, repo, *, locked=False):
    state = state_root(state)
    with mutex(state, locked):
        slot = slot_current(state, pr, generation)
        if (slot['phase'] != 'active' or slot['repo'] != repo or repo != REPO or
                not re.fullmatch('[0-9a-f]{40}', head) or
                slot['markers']['reviewed'] != base64.b64encode((head+'\n').encode()).decode()):
            raise ValueError('merge slot is not reviewed on the PUT head')
        if any(encoded(state, n) != slot['markers'][n] for n in MARKERS): raise ValueError('slot preimage changed')
        task = task_binding(state, pr, slot['branch'])
        if task != slot['task']: raise ValueError('merge task generation changed')
        item = dict(schema='task-merge-slot-intent/v1', repo=repo, pr=int(pr), head=head,
                    base_repo=REPO, base_ref='main',
                    slot_generation=generation, task=task, markers=slot['markers'].copy())
        name = '.task-close/merge-intents/' + intent_key(repo, pr, head) + '.json'
        existing = load(state, name)
        if existing is not None and existing != item: raise ValueError('merge intent conflict')
        store(state, name, item)
        store(state, 'slot-merge-intent-'+str(pr)+'.json', dict(pr=int(pr), head=head))
        return item


def canonical(state, event):
    identity = event['identity']; event_id = digest(identity)
    if (set(identity) != TASK_FIELDS | {'repo', 'pr', 'head', 'base_repo', 'base_ref', 'terminal', 'merge_sha'} or
            identity['base_repo'] != REPO or identity['base_ref'] != 'main' or
            type(identity['pr']) is not int or identity['pr'] <= 0 or
            not re.fullmatch('[0-9a-f]{32}', identity['generation']) or
            not re.fullmatch('[0-9a-f]{64}', identity['packet_sha256']) or
            not re.fullmatch('[0-9a-f]{40}', identity['head'])):
        raise ValueError('terminal event identity fields differ')
    if event.get('schema') != 'task-terminal-event/v1' or event.get('id') != event_id:
        raise ValueError('invalid canonical terminal event')
    if load(state, '.task-close/events/' + event_id + '.json') != event:
        raise ValueError('terminal event is not canonical')
    if identity['repo'] != REPO or identity['terminal'] not in ('merged', 'closed'):
        raise ValueError('terminal repository or kind differs')
    return identity


def result(event, **values):
    output = dict(status='ok', count=None, terminal=event['identity']['terminal'],
                  event_id=event['id'], accounted=False, physical_id=None)
    output.update(values)
    return output


def retire(state, event, *, locked=False):
    state = state_root(state)
    with mutex(state, locked):
        identity = canonical(state, event)
        candidates = []
        for path in sorted(member(state, '.task-close/merge-intents').glob('*.json')):
            intent = load(state, '.task-close/merge-intents/' + path.name)
            if (intent['repo'], intent['pr'], intent['head']) == (identity['repo'], identity['pr'], identity['head']):
                if any(intent['task'].get(k) != identity.get(k) for k in intent['task']):
                    return result(event, status='slot-conflict')
                candidates.append(intent['slot_generation'])
        # CLOSED can precede PUT, so the typed active slot also supplies ownership.
        active = load(state, '.task-close/current-slot.json')
        if active:
            slot = load(state, '.task-close/slots/' + active['generation'] + '.json')
            if slot['pr'] == identity['pr'] and slot['phase'] != 'retired':
                if ((slot['repo'], slot['branch'], slot['head']) !=
                        (identity['repo'], identity['branch'], identity['head']) or
                        any(slot['task'].get(k) != identity.get(k) for k in slot['task'])):
                    return result(event, status='slot-conflict')
                candidates.append(slot['generation'])
        for generation in set(candidates):
            active = load(state, '.task-close/current-slot.json')
            # A newer slot is preserved; the old generation cannot own its bytes.
            if active != dict(generation=generation): continue
            retire_slot(state, identity['pr'], generation, locked=True, terminal=True)
        if not candidates:
            current = read(member(state, 'current'))
            if current and current.split(maxsplit=1)[0] == str(identity['pr']).encode():
                return result(event, status='slot-reconciliation-required')
        return result(event)


def commit(state, event, *, locked=False):
    state = state_root(state)
    with mutex(state, locked):
        identity = canonical(state, event)
        try: value = ledger(state)
        except ValueError as error:
            return result(event, status='accounting-reconciliation-required', reason=str(error))
        eligible = load(state, '.task-close/merge-intents/' + intent_key(identity['repo'], identity['pr'], identity['head'])+'.json')
        physical_id = None; accounted = False
        if identity['terminal'] == 'merged' and eligible:
            if (eligible.get('schema') != 'task-merge-slot-intent/v1' or
                    set(eligible['task']) != TASK_FIELDS or
                    not re.fullmatch('[0-9a-f]{32}', eligible['slot_generation']) or
                    any(eligible.get(k) != identity.get(k) for k in ('repo', 'pr', 'head', 'base_repo', 'base_ref')) or
                    any(eligible['task'].get(k) != identity.get(k) for k in eligible['task'])):
                return result(event, status='accounting-identity-conflict')
            if not re.fullmatch('[0-9a-f]{40}', identity['merge_sha']): raise ValueError('invalid physical merge SHA')
            physical = {k: identity[k] for k in ('repo', 'pr', 'merge_sha')}; physical_id = digest(physical)
            entry = dict(physical=physical, task=eligible['task'], event_id=event['id'])
            if any(x['physical']['pr'] == physical['pr'] and x['physical'] != physical
                   for x in value['merges'].values()):
                return result(event, status='accounting-identity-conflict')
            previous = value['merges'].get(physical_id)
            if previous is not None and previous != entry:
                return result(event, status='accounting-identity-conflict')
            accounted = previous is None
            value['merges'][physical_id] = entry
            store(state, '.task-close/accounting.json', value)
        total = value['baseline'] + len(value['merges'])
        store(state, 'merged', str(total)+'\n', text=True)
        output = result(event); output.update(count=total, physical_id=physical_id, accounted=accounted)
        return output


def main(args):
    command, state, *values = args
    if command == 'count': return count(state)
    if command == 'slot-admit': return admit(state, *values)
    if command == 'slot-status': return slot_status(state, *values)
    if command == 'marker-write': return marker(state, *values)
    if command == 'marker-drop': return marker(state, *values)
    if command == 'slot-retire': return retire_slot(state, *values)
    if command == 'merge-intent':
        locked = values[-1:] == ['--locked']
        return merge_intent(state, *(values[:-1] if locked else values), locked=locked)
    raise ValueError('unknown accounting command')


if __name__ == '__main__':
    try: print(json.dumps(main(sys.argv[1:]), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps(dict(status='reconciliation-required', reason=str(error))), file=sys.stderr)
        sys.exit(1)
