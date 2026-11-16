"""Original projection-effect recovery; never writes a physical projection.

Only an immutable completed worker result or its exact prepared installed
working inode can settle an old known effect. Stage/before/unknown stays held.
"""
import re
from task_close import accounting as a,worker_projections as worker,run_custody as runs,source_profile
from task_close.worker_projection_working import target_matches


def original(state,row):
    go=row['go'];publication=go['publication_id']
    holder=worker.holder_context(go['holder'])
    if (go.get('schema')!='task-effect-go/v1' or go.get('kind')!='projection' or
            not re.fullmatch('[0-9a-f]{32}',publication) or
            not re.fullmatch('[0-9a-f]{64}',go.get('run_custody_id','')) or
            not re.fullmatch('[0-9a-f]{64}',go.get('source_profile_sha256','')) or
            go.get('mode') not in ('working','capture') or not isinstance(go.get('paths'),list) or
            not go['paths'] or len(go['paths'])>64 or len(set(go['paths']))!=len(go['paths']) or
            any(go.get(k)!=holder[k] for k in ('task_code','generation','packet_sha256'))):
        raise ValueError('invalid original projection GO identity')
    for name in go['paths']:worker.allowed(name,holder)
    if ((go['mode']=='working' and go['paths']!=['working-'+str(holder['pr'])]) or
            (go['mode']=='capture' and go['holder'].get('handoff') is not None)):
        raise ValueError('original fixed projection operation differs')
    if (row.get('schema')!='worker-projection-transport/v1' or
            a.load(state,'.task-close/task-effect-go/'+publication+'.json')!=go or
            source_profile.capture()['digest']!=go['source_profile_sha256']):
        raise ValueError('original GO/source profile changed; settlement held')
    capture=a.load(state,'.task-close/run-custody/'+go['run_custody_id']+'.json')
    capture=runs.registered(state,capture)
    if (capture['publisheridentity']!=go['publisheridentity'] or
            any(capture[k]!=go[k] for k in ('task_code','generation','packet_sha256'))):
        raise ValueError('original run/GO identity differs')
    return go,holder


def fingerprints(row):
    return {n:a.digest(dict(value=v,owner=row.get('owners',{}).get(n))) for n,v in row['files'].items()}


def recover(state,row):
    go,holder=original(state,row)
    if row.get('result') is not None:
        if row.get('result_sha256')!=a.digest(row['result']):raise ValueError('original local result bytes changed')
        return row['result']
    with worker.records.locked(state):
        saved=a.load(state,worker.row_path(holder))
        if saved is None:raise ValueError('original local projection result unavailable')
        captured=worker.load_capture(state,worker.holder_context(saved['holder']))
        if any(captured['holder'].get(k)!=holder[k] for k in ('task_code','generation','host','identity','packet_sha256')):
            raise ValueError('original captured Task identity differs')
        if captured['plans']:raise ValueError('terminal plan forbids inferred new projection result')
        if go['mode']=='working':
            key=a.digest(dict(holder=holder,handoff=go['holder'].get('handoff')))
            intent=captured.get('working_ops',{}).get(key)
            if intent is None:raise ValueError('original working effect never produced a retained intent')
            result=intent.get('complete')
            if result is None:
                if (intent.get('after_holder')!=holder or intent.get('handoff')!=go['holder'].get('handoff') or
                        fingerprints(captured)!=row['before']):
                    raise ValueError('original working before identity changed')
                name='working-'+str(holder['pr']);current=worker.read_projection(state,name)
                if not target_matches(current,intent):
                    raise ValueError('original working afterimage unknown; no rewrite without GO')
                proof=go['holder'].get('handoff')
                if proof is not None:
                    if (captured['holder']!=proof['before_holder'] or
                            proof['before_targets']!=[worker.snapshot(captured['holder'],name,captured['files'][name])] or
                            proof['after_claim']!=holder['claim'] or len(captured.get('history',[]))>=32):
                        raise ValueError('original positive working handoff changed')
                    captured.setdefault('history',[]).append(dict(before_holder=captured['holder'],
                        before_target=proof['before_targets'][0],before_image=captured['files'][name],handoff_sha256=a.digest(proof)))
                result=dict(holder=holder,projections=[worker.snapshot(holder,name,current)],handoff=proof)
                if captured['origin_binding'] is None:captured['origin_claim']=holder['claim']
                captured['holder']=holder;captured['files'][name]=current;captured.setdefault('owners',{})[name]=holder
                intent['complete']=result;worker.save_capture(state,holder,captured)
        else:
            files=captured['files'];before=row['before']
            if (not go['paths'] or captured['holder']!=holder or set(files)-set(before)-set(go['paths']) or
                    any(name not in files or fingerprints(captured).get(name)!=value for name,value in before.items()) or
                    any(name not in files or captured.get('owners',{}).get(name)!=holder for name in go['paths'])):
                raise ValueError('original atomic capture result cannot be proven')
            result=dict(holder=holder,projections=[worker.snapshot(holder,n,files[n]) for n in go['paths']],handoff=None)
    return result
