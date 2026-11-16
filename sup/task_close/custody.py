"""Task generation admission and recovery cannot resurrect terminal custody."""
from . import records


def mutable(state,code,generation,holder=None):
    return records.mutable(state,code,generation,holder)


def admission_info(state,code,packet):
    """Only the chooser's captured UUID rows confer postmerge retirement rights."""
    import hashlib
    key=hashlib.sha256(packet.encode()).hexdigest()
    saved=records.load(records.member(state,'.task-close/admissions/'+code+'-'+key+'.json'))
    if saved is None:return dict(rows=[],directory=None)
    if saved.get('schema')!='task-lock-admission/v1' or saved.get('task_code')!=code or saved.get('packet_sha256')!=key:
        raise ValueError('task lock admission changed')
    rows=saved['rows']
    if not isinstance(rows,list):raise ValueError('captured task locks required')
    for row in rows:
        if row.get('slice_id')!=code or row.get('pr') is not None or not row.get('lock_generation'):
            raise ValueError('captured lock admission identity differs')
    if rows:
        from plan_locks import Locks
        import time
        locks=Locks(saved['directory'],time.time(),[],lambda _:None,lambda _:True)
        with locks.transaction():
            actual={r['path']:r for _,r in locks.records()}
            if any(actual.get(r['path'])!=r for r in rows):raise ValueError('captured task lock UUID replaced')
    return dict(rows=rows,directory=saved['directory'])


def admission_locks(state,code,packet):
    return admission_info(state,code,packet)['rows']


def validate_reservations(row):
    """Read exact UUID images without nesting the chooser and claim mutexes."""
    if not row.get('lock_rows'):return
    from plan_locks import Locks
    from repair_lifecycle.records import read
    import json
    import time
    directory=row.get('lock_directory')
    if not directory:raise ValueError('retained Task lock directory unavailable')
    locks=Locks(directory,time.time(),[],lambda _:None,lambda _:True)
    if locks.root.is_symlink():raise ValueError('unsafe Task lock directory')
    for before in row['lock_rows']:
        raw=read(locks.path(before['path']),65536)
        actual=None if raw is None else json.loads(raw)
        bound=dict(before,pr=row.get('pr'),task_generation=row['generation'],packet_sha256=records.packet(row))
        if actual!=before and actual!=bound:raise ValueError('Task lock UUID/preimage changed before GO')


def validate_update(row,fields):
    if set(fields)-{'phase','branch','run','pr','incident'}:raise ValueError('immutable task custody fields')
    if fields.get('phase',row['phase']) not in records.ACTIVE|{'terminal-held','released'}:
        raise ValueError('invalid task transition')
    if row.get('pr') is not None and fields.get('pr',row['pr'])!=row['pr']:
        raise ValueError('bound task PR cannot change')
    for key in ('branch','run'):
        if key in fields and row.get(key) and fields[key]!=row[key]:
            # The reservation's derived branch may be replaced once by the
            # agreed branch before branching, never after an effect begins.
            if key!='branch' or row['phase']!='reserved':raise ValueError('task effect binding cannot change')


def cleanup(state,code,generation,names,holder):
    """Exit cleanup is a bulk inode/preimage CAS under the shared mutex."""
    from . import local_projection_receipts as local
    if not isinstance(names,(list,tuple)) or len(names)>local.MAX_TARGETS:
        raise ValueError('bounded exit projection request required')
    with records.locked(state):
        row=records.task(state,code)
        if row['generation']!=generation or records.context(row)!=holder:
            raise ValueError('exit cleanup lost exact task holder')
        if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task exit projection reconciliation required')
        from .source_profiles import require
        require(state,row)
        local.check_count(row.get('projections',[]))
        targets=[]
        for name in names:
            local.name(name)
            matches=[v for v in row.get('projections',[]) if v.get('host','khalidWorks')=='khalidWorks' and v['path']==name]
            if not matches:
                if local.capture(state,name) is not None:raise ValueError('foreign exit projection retained')
                continue
            for value in matches:
                local.validate(value)
                if value not in targets:targets.append(value)
        local.retire(state,targets)
        return True
