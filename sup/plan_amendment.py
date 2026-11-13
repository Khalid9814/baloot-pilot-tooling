"""Exact, reviewed, digest-bound edge amendments leave source plan immutable."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import copy
from plan_records import artifact,independent,HEX64

def apply_amendment(plan,record,provider):
    ref=record['proposal'];payload=artifact(ref,provider.read);sid=payload['owner']
    declared=plan.get('deferral_sets',{}).get(sid,{})
    edges=payload.get('edges');allowed=declared.get('edges_cut_by_owner_mini_replan',declared.get('boundary_edges',[]))
    if (not HEX64.fullmatch(plan.get('_source_sha256','')) or payload.get('kind')!='DEFERRAL_AMENDMENT' or payload.get('source_sha256')!=plan.get('_source_sha256') or
        not edges or edges!=allowed or not isinstance(payload.get('acceptance'),dict)):
        raise ValueError('amendment must bind exact source and named boundary edges')
    reviews=[artifact(r,provider.read) for r in record['reviews']]
    if len(reviews)!=2 or {r.get('reviewer',{}).get('agent') for r in reviews}!={'Claude','Codex'} or not all(independent(r,payload.get('author'),sid,ref['evidence_sha256']) for r in reviews):raise ValueError('both independent exact amendment reviews required')
    owner=provider.owner.approved(sid,record['owner'])
    if owner.get('question')!=f'Approve deferral amendment {sid} sha256={ref["evidence_sha256"]}?':raise ValueError('owner amendment digest differs')
    result=copy.deepcopy(plan);items={s['slice_id']:s for s in result['slices']}
    if set(payload['acceptance'])!={edge[0] for edge in edges}:raise ValueError('acceptance must cover exactly boundary consumers')
    for target,dep in edges:
        if dep not in declared.get('deferred',[]) or target in declared.get('deferred',[]):raise ValueError('not a deferral boundary')
        item=items[target]
        fields=[key for key in ('depends_on','depends_on_resolved','serialized_after') if dep in (item.get(key) or [])]
        if not fields:raise ValueError('amended edge absent')
        for key in fields:item[key]=[d for d in item[key] if d!=dep]
        item.get('dependency_kinds',{}).pop(dep,None)
    for target,change in payload['acceptance'].items():
        if set(change)!={'before','after'} or items[target].get('acceptance')!=change['before'] or not change['after']:raise ValueError('acceptance before/after differs')
        items[target]['acceptance']=change['after']
    result.setdefault('applied_amendments',[]).append(ref['evidence_sha256']);return result
