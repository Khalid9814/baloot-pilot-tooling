"""Current MINI/pure ancestry independent of scope measurement production.

Rebuild derived rows from source objects and verifier results, never strip caller
fields into an approved identity. Every read uses Provider/Replay transports.
"""
import copy
import json

SCOPE=('scope_resolution','scope_measurement')


def _unique(items, label):
    unique={json.dumps(item,sort_keys=True):item for item in items}
    if len(unique)!=1:raise ValueError('generated lineage needs one '+label)
    return next(iter(unique.values()))


def _mini(engine, original, decision):
    from plan_records import artifact, independent, sha
    payload=artifact(decision,engine.provider.read);bundle=payload.get('slices',[])
    digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
    if decision.get('outcome')!='PASS' or original not in bundle or payload.get('digest')!=digest:
        raise ValueError('generated lineage mini bundle differs')
    if any(key in original for key in (*SCOPE,'scope_resolution_problem','split_children')):
        raise ValueError('mini bundle cannot assert derived lineage metadata')
    gen=original.get('mini_replan') or original.get('generated_by')
    owner=engine.provider.owner.approved(gen,payload['owner'])
    reviews=[artifact(ref,engine.provider.read) for ref in payload.get('reviews',[])]
    if (digest not in owner['question'] or
            {r.get('reviewer',{}).get('agent') for r in reviews}!={'Claude','Codex'} or
            not all(independent(r,payload.get('author'),gen,digest) for r in reviews)):
        raise ValueError('generated lineage mini approval/reviews are not current')


def _root(engine, row):
    """Scoped root parents need immutable bytes and current root adoption too."""
    from pathlib import Path
    from agreement_sources import V53_FILE,V53_SHA256,verified
    from agreement_inputs import APPROVAL
    from agreement_producer_parts.source_routes import KEY
    provider=engine.provider
    if KEY not in provider.inputs:raise ValueError('scoped parent requires captured root provenance')
    routes=json.loads(provider.inputs[KEY])
    raw=verified(provider.file(Path(routes['tasks'])/V53_FILE),V53_SHA256)
    if provider.file(Path(routes['plan']))!=raw:raise ValueError('scoped parent root source differs')
    root=json.loads(raw)
    approval=provider.owner.block(APPROVAL)
    if 'OWNER chat PLAN-APPROVAL v53 ' not in approval or V53_SHA256 not in approval:
        raise ValueError('scoped parent lacks exact root adoption')
    provider.owner.current('PLAN-APPROVAL',{},approval,{})
    return _unique([item for item in root['slices'] if item['slice_id']==row['slice_id']],'root parent')


def _scoped(engine, original, row):
    if 'scope_measurement' in row or 'scope_measurement' in original:
        raise ValueError('scope measurement requires its full verifier before generated admission')
    if 'scope_resolution' not in row:return copy.deepcopy(original)
    from plan_records import artifact
    from plan_scope_resolution import apply_scopes
    provider=engine.provider;sid=row['slice_id'];records=[]
    for record in getattr(provider,'scope_proposals',lambda:[])():
        named=record.get('_scope_id')
        if named is None:named=artifact(record['proposal'],provider.read).get('slice_id')
        if named==sid:records.append(record)
    if len(records)!=1:raise ValueError('generated scope requires one current resolution record')
    plan=copy.deepcopy(engine.plan)
    plan['slices']=[copy.deepcopy(original) if item['slice_id']==sid else item for item in plan['slices']]
    if not any(item['slice_id']==sid for item in plan['slices']):plan['slices'].append(copy.deepcopy(original))
    view=copy.copy(provider);view.plan=plan;view.scope_proposals=lambda:records
    result=apply_scopes(plan,view)
    if result.get('scope_resolution_problems',{}).get(sid):raise ValueError(result['scope_resolution_problems'][sid])
    return _unique([item for item in result['slices'] if item['slice_id']==sid],'resolved source')


def validate(engine, row, visiting=None):
    """Verify ancestry before accepting a pure fallback or aggregate annotation."""
    from plan_records import artifact
    visiting=set() if visiting is None else set(visiting)
    sid=row['slice_id']
    if sid in visiting:raise ValueError('cyclic generated lineage')
    visiting.add(sid)
    if row.get('scope_resolution_problem'):raise ValueError(row['scope_resolution_problem'])
    gen=row.get('mini_replan') or row.get('generated_by')
    decision=engine.deciding(gen,'MINI-REPLAN-APPROVED') if gen else None
    bundle=artifact(decision,engine.provider.read).get('slices',[]) if decision else []
    matches=[item for item in bundle if item.get('slice_id')==sid]
    proposals=list(getattr(engine.provider,'split_proposals',lambda:[])())
    pure=[(p,c) for p in proposals for c in p.get('children',[]) if c.get('slice_id')==sid]
    if matches:
        original=_unique(matches,'mini source');_mini(engine,original,decision)
    elif pure:
        proposal=_unique([p for p,c in pure],'pure receipt')
        original=_unique([c for p,c in pure],'pure source')
        parent=_unique([item for item in engine.plan['slices'] if item['slice_id']==proposal['parent']],'pure parent')
        # Prove the parent's current MINI/root/scope before the existing complete
        # objective/field/union/supervisor-receipt/dual-assent pure verifier.
        if not validate(engine,parent,visiting):raise ValueError('pure parent is no longer approved')
        actual=_unique([item for item in engine.provider.plan['slices'] if item['slice_id']==parent['slice_id']],'provider parent')
        if actual!=parent:raise ValueError('pure verifier parent differs from proved ancestry')
        if not engine.provider.pure_split(original):raise ValueError('pure receipt is no longer valid')
    elif not gen:
        original=_root(engine,row)
    else:raise ValueError('generated slice has no approved source identity')
    inherited=bool(pure and not matches and all(row.get(key)==original.get(key) for key in SCOPE))
    restored=copy.deepcopy(original) if inherited else _scoped(engine,original,row)
    if 'scope_measurement' in row or 'scope_measurement' in original:
        raise ValueError('scope measurement requires its full verifier before generated admission')
    if 'split_children' in row:
        actual=_unique([item for item in engine.provider.plan['slices'] if item['slice_id']==sid],'aggregate provider parent')
        if actual!=row:raise ValueError('aggregate verifier parent differs from proved ancestry')
        partition=_unique([p for p in proposals if p.get('parent')==sid],'aggregate partition')
        children=partition.get('children',[])
        if (not children or sorted(child['slice_id'] for child in children)!=row['split_children'] or
                not all(engine.provider.pure_split(child) for child in children)):
            raise ValueError('aggregate marker lacks its exact valid pure partition')
        restored=dict(restored,split_children=sorted(child['slice_id'] for child in children))
    if restored!=row:raise ValueError('generated row differs from its verified source and derived fields')
    return True
