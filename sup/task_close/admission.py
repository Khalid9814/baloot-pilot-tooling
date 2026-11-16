"""Carry exact chooser reservation UUIDs into canonical Task custody."""
from . import records


def captured(env,admitted,raw):
    import hashlib
    rows=[];locks=getattr(env,'locks',None)
    if locks is not None:
        with locks.transaction():
            for path,_,_ in getattr(env,'acquired',[]):
                row=records.load(path,65536)
                expected=getattr(env,'acquired_rows',{}).get(str(path))
                if row!=expected or row is None:raise ValueError('chooser lock changed before publication')
                rows.append(row)
    if {r['path'] for r in rows}!=set(admitted.get('lock_files',[])):
        raise ValueError('exact chooser lock reservation snapshot required')
    return dict(schema='task-lock-admission/v1',task_code=admitted['slice_id'],
                packet_sha256=hashlib.sha256(raw).hexdigest(),rows=rows,
                directory=str(locks.root) if locks is not None else None)


def path(state,value):
    return records.member(state,'.task-close/admissions/'+value['task_code']+'-'+value['packet_sha256']+'.json')


def install(state,value):
    records.save(path(state,value),value)
