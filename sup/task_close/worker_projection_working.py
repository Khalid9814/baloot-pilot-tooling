"""Atomic actual-actor working projection, including positive claim handoff.

Only working-<bound PR> is transferable. Central RPC validates the same old
snapshot/new current v2 claim before accepting the returned registration.
"""
import os
import re
import uuid
from task_close import worker_projections as w


def same_task(before, after):
    return all(before.get(k) == after.get(k) for k in
               ('task_code', 'generation', 'host', 'identity', 'packet_sha256', 'pr'))


def handoff(row, holder, proof, name):
    before = row['holder']
    if (not isinstance(proof, dict) or set(proof) != {'schema', 'before_holder', 'before_targets', 'after_claim'} or
            proof['schema'] != 'worker-projection-handoff/v1' or proof['before_holder'] != before or
            proof['after_claim'] != holder['claim'] or holder['claim'] is None or not same_task(before, holder) or
            (before.get('claim') or {}).get('generation') == holder['claim']['generation'] or
            name not in row['files'] or 'handoff' in before or
            proof['before_targets'] != [w.snapshot(before, name, row['files'][name])]):
        raise ValueError('working projection lacks exact positive claim handoff')
    if len(row.get('history', [])) >= 32: raise ValueError('working handoff history requires reconciliation')


def prepare(state, name, holder, before, proof):
    data = (str(w.actor_pid(holder))+'\n').encode(); stage = '.worker-working-'+uuid.uuid4().hex
    with w.parent_fd(state, name) as (directory, _):
        fd = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
            inode = w.stamp(os.fstat(stream.fileno()))
        os.fsync(directory)
    return dict(after_holder=holder, handoff=proof, before=before, stage=stage,
                target=dict(sha256=w.sha(data), dev=inode['dev'], ino=inode['ino']), complete=None)


def target_matches(current, intent):
    return (current is not None and current['sha256'] == intent['target']['sha256'] and
            all(current['stamp'][k] == intent['target'][k] for k in ('dev', 'ino')))


def install(state, name, intent):
    """The staged inode is recorded before rename, so replay cannot adopt an ABA."""
    current = w.read_projection(state, name)
    if target_matches(current, intent): return current
    if current != intent['before']: raise ValueError('foreign working projection retained before write')
    stage = intent['stage']
    if not re.fullmatch(r'\.worker-working-[0-9a-f]{32}', stage): raise ValueError('unsafe working stage')
    prepared = w.read_projection(state, stage)
    if not target_matches(prepared, intent): raise ValueError('working stage identity changed or unavailable')
    with w.parent_fd(state, name) as (directory, leaf):
        # All actual writers must use this worker claim mutex. Recheck exact
        # before bytes/inode after opening the no-follow directory descriptor.
        if w.read_projection(state, name) != current: raise ValueError('working projection changed before rename')
        os.replace(stage, leaf, src_dir_fd=directory, dst_dir_fd=directory); os.fsync(directory)
    current = w.read_projection(state, name)
    if not target_matches(current, intent): raise ValueError('working afterimage differs')
    return current


def working(state, supplied):
    state = w.worker(state); holder = w.holder_context(supplied); proof = supplied.get('handoff')
    if holder['pr'] is None: raise ValueError('bound PR required for working projection')
    w.actual_actor(holder['claim'] or dict(pid=holder['identity']['pid'], identity=holder['identity']))
    name = 'working-'+str(holder['pr']); operation_id = w.a.digest(dict(holder=holder, handoff=proof))
    with w.records.locked(state):
        row = w.a.load(state, w.row_path(holder))
        if row is None:
            if proof is not None: raise ValueError('handoff has no previous local captured owner')
            origin = None if holder['claim'] is not None else w.binding(state, holder, required=True)
            row = dict(schema='worker-projection-capture/v1',holder=holder,files={},owners={},plans={},
                       history=[],working_ops={},origin_binding=origin,origin_claim=holder['claim'])
        else:
            row = w.load_capture(state, w.holder_context(row['holder']))
        if row['plans']: raise ValueError('terminal plan blocks working publication')
        intent = row.setdefault('working_ops', {}).get(operation_id)
        if intent is not None:
            if intent['after_holder'] != holder or intent['handoff'] != proof:
                raise ValueError('working publication identity changed')
            if intent['complete'] is not None: return intent['complete']
        else:
            if len(row['working_ops']) >= 32: raise ValueError('working publication history requires reconciliation')
            if row['holder'] != holder:
                before = row['holder']
                first_binding = (proof is None and name not in row['files'] and before.get('claim') is None and
                    before.get('pr') in (None,holder['pr']) and all(before.get(k) == holder[k] for k in
                    ('task_code','generation','host','identity','packet_sha256')))
                if not first_binding: handoff(row, holder, proof, name)
            elif proof is not None: raise ValueError('unnecessary working handoff retained for reconciliation')
            current = w.read_projection(state, name); old = row['files'].get(name)
            if current is not None and (old is None or current != old):
                raise ValueError('working publication cannot adopt foreign existing bytes')
            if current is not None and proof is None:
                if current['sha256'] != w.sha((str(w.actor_pid(holder))+'\n').encode()):
                    raise ValueError('existing working projection has another actor')
                result = dict(holder=holder,projections=[w.snapshot(holder,name,current)],handoff=None)
                row['working_ops'][operation_id] = dict(after_holder=holder,handoff=None,complete=result)
                w.save_capture(state,holder,row);return result
            intent = prepare(state, name, holder, current, proof)
            row['working_ops'][operation_id] = intent; w.save_capture(state,holder,row)
        current = install(state, name, intent)
        if proof is not None:
            row.setdefault('history', []).append(dict(before_holder=row['holder'],
                before_target=w.snapshot(row['holder'],name,row['files'][name]),
                before_image=row['files'][name],handoff_sha256=w.a.digest(proof)))
        if row['origin_binding'] is None: row['origin_claim'] = holder['claim']
        row['holder'] = holder; row['files'][name] = current; row.setdefault('owners', {})[name] = holder
        result = dict(holder=holder,projections=[w.snapshot(holder,name,current)],handoff=proof)
        intent['complete'] = result; w.save_capture(state,holder,row)
        return result
