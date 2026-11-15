"""Reviewed scope overlays preserve the immutable approved source plan."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import copy
from plan_records import artifact, independent, HEX40, HEX64
from packet_scope import EXACT_PATH


def concrete(paths):
    return (isinstance(paths,list) and bool(paths) and all(isinstance(p,str) for p in paths) and len(paths)==len(set(paths)) and
            all(isinstance(p,str) and EXACT_PATH.fullmatch(p) and
                not any(part in ('.','..') for part in p.split('/')) for p in paths))


def validate_scope(plan,record,provider,by_id,seen):
    from scope_production.contract import record_artifact,validate_record
    proposal=record.get('proposal',{});payload=record_artifact(provider,proposal)
    sid=payload.get('slice_id')
    if not isinstance(sid,str):raise ValueError('scope resolution needs a slice identity')
    s=by_id.get(sid)
    if not s or sid in seen:raise ValueError('scope resolution missing/duplicate slice')
    seen.add(sid)
    if payload.get('kind')=='SCOPE_MEASUREMENT':
        payload,metadata=validate_record(plan,s,record,provider)
        if record.get('_scope_id',sid)!=sid:raise ValueError('scope measurement filename differs')
        s['expected_files']=payload['expected_files'];s['scope_measurement']=metadata
        return
    if (payload.get('kind')!='SCOPE_RESOLUTION' or payload.get('objective')!=s.get('objective') or
            not HEX64.fullmatch(plan.get('_source_sha256','')) or payload.get('source_sha256')!=plan['_source_sha256'] or
            not HEX40.fullmatch(payload.get('base','')) or not HEX64.fullmatch(payload.get('packet_sha256','')) or
            not concrete(payload.get('expected_files'))):
        raise ValueError('scope resolution source/objective/concrete paths differ')
    reviews=[artifact(ref,provider.read) for ref in record.get('reviews',[])]
    if (len(reviews)!=2 or not all(isinstance(r.get('reviewer'),dict) for r in reviews) or
            {r['reviewer'].get('agent') for r in reviews}!={'Claude','Codex'} or
            not all(independent(r,payload.get('author'),sid,proposal['evidence_sha256'],payload['base'],s['objective']) for r in reviews)):
        raise ValueError('scope resolution needs both independent exact-payload reviews')
    if record.get('_scope_id',sid)!=sid:raise ValueError('scope resolution filename differs')
    s['expected_files']=payload['expected_files']
    s['scope_resolution']=dict(packet_sha256=payload['packet_sha256'],base=payload['base'],evidence_sha256=proposal['evidence_sha256'])


def apply_scopes(plan,provider):
    result=copy.deepcopy(plan);seen=set();by_id={s['slice_id']:s for s in result['slices']}
    for record in getattr(provider,'scope_proposals',lambda:[])():
        from scope_production.overlays import record_id
        sid=record_id(record,provider)
        try:
            if not isinstance(record,dict):raise ValueError('scope wrapper must be an object')
            if record.get('_scope_error'):raise ValueError(record['_scope_error'])
            # Decode only for attributing an invalid record to its own slice.
            # The authoritative use below still requires the artifact hash/reviews.
            if sid is None:
                import json
                from scope_production.contract import record_artifact
                sid=record_artifact(provider,record['proposal']).get('slice_id')
            validate_scope(plan,record,provider,by_id,seen)
        except (ValueError,KeyError,TypeError,OSError) as exc:
            problem='scope resolution unresolved: '+str(exc)
            result.setdefault('scope_resolution_problems',{})[str(sid)]=problem
            if isinstance(sid,str) and sid in by_id:by_id[sid]['scope_resolution_problem']=problem
    return result


def scope_records(paths,read):
    import json
    result=[]
    for path in paths:
        try:
            value=json.loads(read(path))
            if not isinstance(value,dict):raise ValueError('scope wrapper must be an object')
            value=dict(value,_scope_id=path.stem)
        except (ValueError,OSError) as exc:value=dict(_scope_id=path.stem,_scope_error=str(exc))
        result.append(value)
    return result
