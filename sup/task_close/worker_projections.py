"""Worker-local frozen projection capture and terminal CAS; no SSH or transport.

The trusted supervisor obtains plans over its existing worker -> central RPC.
Projection writers must share the worker's .claimlock.mutex with this module.
"""
from contextlib import contextmanager
import base64
import hashlib
import json
import math
import os
import re
import stat
import sys
from pathlib import Path
if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if any(p.name == 'generations' for p in Path(__file__).resolve().parents):
        from landed_entry import fence
        fence(__file__)
from task_close import accounting as a, records

LIMIT = 1024*1024


def sha(raw): return hashlib.sha256(raw).hexdigest()


def holder_context(holder):
    identity = holder['identity']
    value = dict(task_code=records.sid(holder['task_code']), generation=holder['generation'],
                 host=holder['host'], identity={k: identity[k] for k in ('pid', 'boot', 'created')},
                 claim=holder.get('claim'),
                 packet_sha256=holder.get('packet_sha256'), slot=holder['slot'], pr=holder.get('pr'))
    if isinstance(holder.get('packet'), str):
        packet = sha(holder['packet'].encode())
        if value['packet_sha256'] not in (None, packet): raise ValueError('holder packet digest differs')
        value['packet_sha256'] = packet
    if (value['host'] not in ('khalidWorks', 'sknana') or not re.fullmatch('[0-9a-f]{32}', value['generation']) or
            not re.fullmatch('[0-9a-f]{64}', value['packet_sha256'] or '') or
            type(value['slot']) is not int or value['slot'] <= 0 or
            type(identity['pid']) is not int or identity['pid'] <= 0 or
            not isinstance(identity['boot'], str) or not identity['boot'] or
            type(identity['created']) not in (int, float) or not math.isfinite(identity['created']) or
            identity['created'] <= 0 or (value['pr'] is not None and
            (type(value['pr']) is not int or value['pr'] <= 0))):
        raise ValueError('exact worker task holder required')
    if value['claim'] is not None:
        claim = value['claim']; actor = claim['identity']
        if (claim.get('host') != 'sknana' or type(claim.get('pid')) is not int or claim['pid'] <= 0 or
                not re.fullmatch('[0-9a-f]{32}', claim.get('generation', '')) or
                actor.get('pid') != claim['pid'] or not isinstance(actor.get('boot'), str) or not actor['boot'] or
                type(actor.get('created')) not in (int, float) or not math.isfinite(actor['created']) or
                actor['created'] <= 0 or value['pr'] is None):
            raise ValueError('exact bound worker claim actor required')
    elif value['host'] != 'sknana':
        raise ValueError('foreign creator requires actual worker claim context')
    return value


def actual_actor(claim):
    import psutil
    pid = claim['pid']
    try:
        if (pid not in {os.getpid(), *(p.pid for p in psutil.Process().parents())} or
                Path('/proc/sys/kernel/random/boot_id').read_text().strip() != claim['identity']['boot'] or
                psutil.Process(pid).create_time() != claim['identity']['created']):
            raise ValueError('worker actor is not the actual local process ancestor')
    except (OSError, psutil.Error) as error:
        raise ValueError('worker actor process identity is uncertain') from error


def actor_pid(holder):
    return holder['claim']['pid'] if holder['claim'] is not None else holder['identity']['pid']


def worker(state):
    if os.environ.get('BALOOT_HOST') != 'sknana' or os.environ.get('BALOOT2_SHADOW', '1') != '0':
        raise ValueError('worker projection writes require explicit live sknana supervisor')
    return records.root(state)


def allowed(name, holder):
    slot = str(holder['slot'])
    if name in ('claims/slot'+slot, 'task-lease-slot'+slot+'.json'): return
    if (isinstance(name, str) and len(name) <= 255 and
            re.fullmatch(r'priority-task\.(?:inflight|taken)-slot'+slot+r'-[A-Za-z0-9._-]+\.md', name)):
        return
    if holder['pr'] is not None and name == 'working-'+str(holder['pr']): return
    raise ValueError('unrecognized or foreign worker projection family')


@contextmanager
def parent_fd(state, name):
    """Fixed one-level claims family; every directory open refuses symlinks."""
    root = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory = root
    try:
        if name.startswith('claims/'):
            try: directory = os.open('claims', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
            except FileNotFoundError:
                yield None, name.split('/')[-1]; return
        yield directory, name.split('/')[-1]
    finally:
        if directory != root: os.close(directory)
        os.close(root)


def stamp(value):
    return {key: getattr(value, 'st_'+key) for key in ('dev', 'ino', 'size', 'mtime_ns', 'ctime_ns')}


def read_projection(state, name):
    with parent_fd(state, name) as (directory, leaf):
        if directory is None: return None
        try: fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except FileNotFoundError: return None
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > LIMIT:
                raise ValueError('regular bounded worker projection required')
            raw = stream.read(LIMIT+1); after = os.fstat(stream.fileno())
        current = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
        if (len(raw) != before.st_size or stamp(before) != stamp(after) or
                stamp(after) != stamp(current) or not stat.S_ISREG(current.st_mode)):
            raise ValueError('worker projection changed during read')
        return dict(data=base64.b64encode(raw).decode(), sha256=sha(raw), stamp=stamp(after))


def binding(state, holder, *, required):
    name = 'task-lease-slot'+str(holder['slot'])+'.json'; captured = read_projection(state, name)
    if captured is None:
        if required: raise ValueError('positive local task-slot binding required before capture')
        return
    row = json.loads(base64.b64decode(captured['data'], validate=True))
    if (row.get('task_code') != holder['task_code'] or row.get('generation') != holder['generation'] or
            row.get('host') != holder['host'] or not isinstance(row.get('packet'), str) or
            sha(row['packet'].encode()) != holder['packet_sha256'] or
            any(row.get('identity', {}).get(k) != v for k, v in holder['identity'].items()) or
            row.get('pr') not in (None, holder['pr'])):
        raise ValueError('foreign worker slot generation or holder')
    return captured


def row_path(holder):
    return '.task-close/worker-projections/'+holder['generation']+'.json'


def load_capture(state, holder):
    row = a.load(state, row_path(holder))
    if row is not None:
        before = row.get('holder', {})
        if (row.get('schema') != 'worker-projection-capture/v1' or
                any(before.get(k) != holder[k] for k in holder if k != 'pr') or
                before.get('pr') not in (None, holder['pr'])):
            raise ValueError('worker projection generation custody changed')
        origin = row.get('origin_binding')
        if origin is None:
            valid = holder['claim'] is not None and row.get('origin_claim') == holder['claim']
        else:
            valid = isinstance(origin, dict) and sha(base64.b64decode(origin['data'], validate=True)) == origin['sha256']
        if not valid: raise ValueError('worker projection original binding proof is missing or changed')
        if origin is not None:
            lease = json.loads(base64.b64decode(origin['data'],validate=True))
            if (any(lease.get(k) != holder[k] for k in ('task_code','generation','host')) or
                    records.packet(lease) != holder['packet_sha256'] or
                    any(lease.get('identity',{}).get(k) != v for k,v in holder['identity'].items())):
                raise ValueError('worker captured origin belongs to another Task')
        for name, value in row['files'].items():
            owner = row.get('owners', {}).get(name, before)
            if any(owner.get(k) != holder[k] for k in ('task_code', 'generation', 'host', 'identity', 'packet_sha256')):
                raise ValueError('worker projection captured owner has another Task')
            allowed(name, owner)
            if sha(base64.b64decode(value['data'], validate=True)) != value['sha256']:
                raise ValueError('worker captured projection bytes differ')
    return row


def snapshot(holder, name, value):
    return dict(host='sknana', path=name, sha256=value['sha256'],
                task_code=holder['task_code'], generation=holder['generation'])


def save_capture(state, holder, row):
    if len(json.dumps(row).encode()) > 4*LIMIT:
        raise ValueError('worker projection capture retention budget reached')
    a.store(state, row_path(holder), row)


def claims_owner(value, holder):
    raw = base64.b64decode(value['data'], validate=True).decode()
    codes = re.findall(r'^TASK_CODE: ([A-Za-z0-9][A-Za-z0-9._-]*)$', raw, re.M)
    contexts = re.findall(r'^TASK_CUSTODY: (.+)$', raw, re.M)
    if codes != [holder['task_code']] or len(contexts) != 1:
        raise ValueError('claim projection lacks exact Task generation')
    row = json.loads(contexts[0])
    if (any(row.get(k) != holder[k] for k in ('task_code', 'generation', 'host')) or
            not isinstance(row.get('packet'), str) or sha(row['packet'].encode()) != holder['packet_sha256'] or
            any(row.get('identity', {}).get(k) != v for k, v in holder['identity'].items())):
        raise ValueError('claim projection has foreign Task custody')


def capture(state, holder, names):
    """Freeze real bytes locally; return snapshots for authenticated central registration."""
    state = worker(state); holder = holder_context(holder)
    if not isinstance(names, list) or len(names) > 64 or len(set(names)) != len(names):
        raise ValueError('bounded exact worker projection names required')
    for name in names: allowed(name, holder)
    actual_actor(holder['claim'] or dict(pid=holder['identity']['pid'], identity=holder['identity']))
    with records.locked(state):
        row = load_capture(state, holder)
        needs_slot = holder['claim'] is None or any(not n.startswith('working-') for n in names)
        origin = binding(state, holder, required=row is None and needs_slot) if needs_slot else None
        if origin is None and holder['claim'] is not None and any(not n.startswith('working-') for n in names):
            raise ValueError('non-working projections require positive task-slot binding')
        if row is None:
            row = dict(schema='worker-projection-capture/v1', holder=holder, files={}, owners={}, plans={}, history=[], working_ops={}, origin_binding=origin, origin_claim=holder['claim'])
        if row['plans']: raise ValueError('worker terminal plan blocks later capture')
        if origin is not None and row['origin_binding'] is None: row['origin_binding'] = origin
        for name in names:
            value = read_projection(state, name)
            if value is None: continue
            if name.startswith('claims/'): claims_owner(value, holder)
            if name.startswith('working-') and base64.b64decode(value['data']).strip() != str(actor_pid(holder)).encode():
                raise ValueError('working projection has another process owner')
            previous = row['files'].get(name)
            if previous is not None and previous != value:
                raise ValueError('worker projection preimage changed after capture')
            row['files'][name] = value; row.setdefault('owners', {})[name] = holder
        row['holder'] = holder; save_capture(state, holder, row)
        return [snapshot(holder, name, value) for name, value in sorted(row['files'].items())]


def validate_plan(plan, holder, row):
    identity = plan['identity']; task = plan['task']; event_id = plan['event_id']
    if (set(identity) != a.TASK_FIELDS | {'repo', 'pr', 'head', 'base_repo', 'base_ref', 'terminal', 'merge_sha'} or
            type(identity.get('pr')) is not int or identity['pr'] <= 0 or
            identity.get('base_repo') != records.REPO or identity.get('base_ref') != 'main' or
            not re.fullmatch('[0-9a-f]{40}', identity.get('head', '')) or
            not isinstance(identity.get('branch'), str) or not identity['branch'] or
            (identity.get('terminal') == 'merged' and not re.fullmatch('[0-9a-f]{40}', identity.get('merge_sha') or '')) or
            (identity.get('terminal') == 'closed' and identity.get('merge_sha') is not None) or
            plan.get('schema') != 'worker-projection-plan/v1' or plan.get('host') != 'sknana' or
            not re.fullmatch('[0-9a-f]{64}', event_id) or a.digest(identity) != event_id or
            any(identity.get(k) != holder[k] for k in ('task_code', 'generation', 'packet_sha256')) or
            any(task.get(k) != holder[k] for k in ('task_code', 'generation', 'packet_sha256')) or task.get('host') != 'sknana' or
            task.get('phase') != 'closing' or task.get('terminal_event') != event_id or
            task.get('pr') != identity.get('pr') or holder['pr'] not in (None, task.get('pr')) or
            identity.get('repo') != records.REPO or identity.get('terminal') not in ('merged', 'closed')):
        raise ValueError('worker projection plan lacks exact central closing generation')
    targets = plan['targets']
    if not isinstance(targets, list) or len(targets) > 64: raise ValueError('invalid worker projection targets')
    seen = set()
    for value in targets:
        name = value['path']; allowed(name, row.get('owners', {}).get(name, holder))
        if name in seen or name not in row['files'] or value != snapshot(holder, name, row['files'][name]):
            raise ValueError('worker target is not a previously captured exact digest')
        seen.add(name)
    return event_id, targets


def unlink_exact(state, name, expected):
    """Caller holds the mutex also required of every local projection writer."""
    with parent_fd(state, name) as (directory, leaf):
        if directory is None: raise ValueError('worker projection directory changed')
        current = os.stat(leaf, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(current.st_mode) or stamp(current) != expected['stamp']:
            raise ValueError('worker projection inode changed before unlink')
        os.unlink(leaf, dir_fd=directory); os.fsync(directory)


def output(event_id, plan_id, targets, receipts, *, reason=None,ack_token=None):
    held = reason is not None or any(value['status'] not in ('retired', 'absent') for value in receipts)
    value = dict(schema='worker-projection-receipt/v1', host='sknana', event_id=event_id,
                 plan_sha256=plan_id, status='held' if held else 'retired', targets=targets, receipts=receipts)
    if reason is not None: value['reason'] = reason
    if ack_token is not None:value['ack_token']=ack_token
    return value


def apply(state, holder, plan):
    """Apply only central immutable targets already frozen by this worker.

    Parent RPC validates the returned receipt against the canonical current
    closing task/event before ACK. This module supplies no central authority.
    """
    state = worker(state); holder = holder_context(holder)
    with records.locked(state):
        row = load_capture(state, holder)
        if row is None: raise ValueError('worker projection capture is missing')
        event_id, targets = validate_plan(plan, holder, row); plan_id = a.digest(plan)
        if row['plans'] and event_id not in row['plans']:
            raise ValueError('worker generation already has another terminal event')
        journal = row['plans'].get(event_id)
        if journal is not None and journal['plan_sha256'] != plan_id:
            raise ValueError('immutable worker projection plan changed')
        if journal is None:
            journal = dict(plan_sha256=plan_id, targets=targets, steps={}, complete=None)
            row['plans'][event_id] = journal; save_capture(state, holder, row)
        if journal['complete'] is not None: return journal['complete']
        if any(v.get('complete') is None for v in row.get('working_ops', {}).values()):
            return output(event_id, plan_id, targets, [], reason='working publication outcome unresolved',ack_token=plan.get('ack_token'))
        receipts = []
        try:
            for target in targets:
                if not target['path'].startswith('working-'):
                    binding(state, row.get('owners', {}).get(target['path'], holder), required=False)
            # A changed foreign file holds the whole batch before first unlink.
            for target in targets:
                name = target['path']; current = read_projection(state, name)
                if current is not None and current != row['files'][name]:
                    return output(event_id, plan_id, targets, [], reason='foreign projection retained: '+name,ack_token=plan.get('ack_token'))
        except (OSError, ValueError, TypeError, KeyError) as error:
            return output(event_id, plan_id, targets, [], reason=type(error).__name__+': '+str(error),ack_token=plan.get('ack_token'))
        for target in targets:
            name = target['path']; expected = row['files'][name]
            step = journal['steps'].get(name)
            if step is not None and step['status'] in ('retired', 'absent'):
                receipts.append(step); continue
            if step is None:
                step = dict(target, status='pending')
                journal['steps'][name] = step; save_capture(state, holder, row)
            current = read_projection(state, name)
            if current is not None:
                if current != expected: return output(event_id, plan_id, targets, receipts, reason='projection changed during retirement',ack_token=plan.get('ack_token'))
                unlink_exact(state, name, expected); status = 'retired'
            else:
                # Absence is positively read under the same writer mutex; its
                # captured origin and prior intent remain available for replay.
                with parent_fd(state, name) as (directory, _):
                    if directory is not None: os.fsync(directory)
                status = 'absent'
            step = dict(target, status=status); journal['steps'][name] = step
            save_capture(state, holder, row); receipts.append(step)
        complete = output(event_id, plan_id, targets, receipts,ack_token=plan.get('ack_token'))
        journal['complete'] = complete; save_capture(state, holder, row)
        return complete


def pending(state):
    """Bounded rotating worker -> central flush; a bad item never grants ACK."""
    state = worker(state); result = []
    with records.locked(state):
        paths = sorted(records.member(state, '.task-close/worker-projections').glob('*.json'))
        cursor = a.load(state, '.task-close/worker-projection-cursor.json') or {}
        start = next((i+1 for i,p in enumerate(paths) if p.name == cursor.get('last')), 0)
        for path in (paths[start:]+paths[:start])[:64]:
            holder = None
            try:
                row = a.load(state, '.task-close/worker-projections/'+path.name)
                holder = holder_context(row['holder']); row = load_capture(state, holder)
                if path.stem != holder['generation']: raise ValueError('worker capture filename differs')
                result.append(dict(status='pending',holder=holder,
                    projections=[snapshot(holder,n,v) for n,v in sorted(row['files'].items())],
                    receipts=[v['complete'] for v in row['plans'].values() if v['complete'] is not None],
                    working_pending=[dict(operation_id=k,holder=v['after_holder'],handoff=v['handoff'])
                        for k,v in row.get('working_ops',{}).items() if v.get('complete') is None]))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                diagnostic = dict(status='held',holder=holder,capture=path.name,error=type(error).__name__,reason=str(error)[:200],
                                  projections=[],receipts=[],working_pending=[])
                a.store(state,'.task-close/worker-projection-errors/'+path.name,diagnostic)
                result.append(diagnostic);print(json.dumps(diagnostic,sort_keys=True),file=sys.stderr)
            a.store(state,'.task-close/worker-projection-cursor.json',dict(last=path.name))
    return result


def working(state, holder):
    from task_close.worker_projection_working import working as publish_working
    return publish_working(state, holder)


def main(args):
    command, state, *values = args
    if command == 'working' and len(values) == 1: return working(state, json.loads(values[0]))
    if command == 'capture':
        slot, pr, encoded, *names = values
        holder = json.loads(encoded); holder['slot'] = int(slot)
        holder['pr'] = None if pr == '-' else int(pr)
        return capture(state, holder, names)
    if command == 'apply':
        if len(values) != 1: raise ValueError('one worker holder context required')
        raw = sys.stdin.buffer.read(4*LIMIT+1)
        if len(raw) > 4*LIMIT: raise ValueError('worker projection plan exceeds byte bound')
        return apply(state, json.loads(values[0]), json.loads(raw))
    if command == 'pending' and not values: return pending(state)
    raise ValueError('invalid worker projection command')


if __name__ == '__main__':
    try: print(json.dumps(main(sys.argv[1:]), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(json.dumps(dict(status='held', reason=type(error).__name__+': '+str(error))))
        sys.exit(1)
