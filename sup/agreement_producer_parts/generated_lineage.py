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


def root_plan(provider):
    """Scoped root parents need immutable bytes and current root adoption too."""
    from pathlib import Path
    from agreement_sources import V53_FILE,V53_SHA256,verified
    from agreement_inputs import APPROVAL
    from agreement_producer_parts.source_routes import KEY
    if KEY not in provider.inputs:raise ValueError('scoped parent requires captured root provenance')
    routes=json.loads(provider.inputs[KEY])
    raw=verified(provider.file(Path(routes['tasks'])/V53_FILE),V53_SHA256)
    if provider.file(Path(routes['plan']))!=raw:raise ValueError('scoped parent root source differs')
    root=json.loads(raw)
    approval=provider.owner.block(APPROVAL)
    if 'OWNER chat PLAN-APPROVAL v53 ' not in approval or V53_SHA256 not in approval:
        raise ValueError('scoped parent lacks exact root adoption')
    provider.owner.current('PLAN-APPROVAL',{},approval,{})
    root['_source_sha256']=V53_SHA256
    return root


def _scoped(engine, original, row):
    if not any(key in row for key in SCOPE):return copy.deepcopy(original)
    from plan_records import artifact
    from plan_scope_resolution import apply_scopes
    provider=engine.provider;sid=row['slice_id'];records=[]
    for record in getattr(provider,'scope_proposals',lambda:[])():
        named=record.get('_scope_id')
        if named is None:
            from scope_production.contract import record_artifact
            named=record_artifact(provider,record['proposal']).get('slice_id')
        if named==sid:records.append(record)
    if len(records)!=1:raise ValueError('generated scope requires one current resolution record')
    plan=copy.deepcopy(engine.plan)
    plan['slices']=[copy.deepcopy(original) if item['slice_id']==sid else item for item in plan['slices']]
    if not any(item['slice_id']==sid for item in plan['slices']):plan['slices'].append(copy.deepcopy(original))
    view=copy.copy(provider);view.plan=plan;view.scope_proposals=lambda:records
    result=apply_scopes(plan,view)
    if result.get('scope_resolution_problems',{}).get(sid):raise ValueError(result['scope_resolution_problems'][sid])
    return _unique([item for item in result['slices'] if item['slice_id']==sid],'resolved source')


def resolve(engine, row, visiting=None):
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
    kind='mini' if matches else 'pure' if pure else 'root'
    proposal=None;parent=None;partition=None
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
        root=root_plan(engine.provider)
        original=_unique([item for item in root['slices'] if item['slice_id']==sid],'root parent')
    else:raise ValueError('generated slice has no approved source identity')
    inherited=bool(pure and not matches and all(row.get(key)==original.get(key) for key in SCOPE))
    restored=copy.deepcopy(original) if inherited or kind=='root' else _scoped(engine,original,row)
    if kind=='root':
        from scope_production.overlays import scoped,record_id
        from plan_amendment import apply_amendment
        transformed=copy.deepcopy(root)
        for amendment in engine.provider.amendment_proposals():
            try:transformed=apply_amendment(transformed,amendment,engine.provider)
            except (ValueError,KeyError,TypeError,OSError):continue
        transformed=scoped(transformed,engine.provider,[r for r in engine.provider.scope_proposals()
            if record_id(r,engine.provider) in {s['slice_id'] for s in root['slices']}])
        restored=_unique([item for item in transformed['slices'] if item['slice_id']==sid],'transformed root parent')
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
    return dict(kind=kind,original=copy.deepcopy(original),decision=decision if kind=='mini' else None,
                proposal=proposal,parent=parent['slice_id'] if parent else None,aggregate=partition)


def validate(engine,row,visiting=None):
    resolve(engine,row,visiting)
    return True


class _Construction:
    """Private, call-local proof state; never instantiated from a serialized row."""
    def __init__(self,plan,provider):
        if root_plan(provider)!=plan:raise ValueError('scope construction must start from the pinned original plan')
        self.rows=copy.deepcopy({row['slice_id']:row for row in plan['slices']})
        self.source_rows=copy.deepcopy(self.rows)

    def parent(self,row):
        if row.get('scope_resolution_problem') or self.rows.get(row['slice_id'])!=row:
            raise ValueError('pure parent differs from canonical scope/amendment construction')

    def source(self,row):
        self.parent(row)
        return copy.deepcopy(self.source_rows[row['slice_id']])

    def scopes(self,plan,provider,records):
        from scope_production.overlays import scoped
        for row in plan['slices']:
            if self.rows.get(row['slice_id'])!=row:raise ValueError('scope construction row changed outside verified transforms')
        result=scoped(plan,provider,records)
        self.rows=copy.deepcopy({row['slice_id']:row for row in result['slices']})
        return result

    def amendment(self,plan,provider,record):
        from plan_amendment import apply_amendment
        result=apply_amendment(plan,record,provider)
        # Register only after full current Owner/dual-review amendment validation.
        self.source_rows=copy.deepcopy({row['slice_id']:row for row in result['slices']})
        self.rows=copy.deepcopy({row['slice_id']:row for row in result['slices']})
        return result

    def mini(self,engine,children):
        for child in children:
            if not engine.generated(child):raise ValueError('mini construction source refused')
        self.source_rows.update(copy.deepcopy({row['slice_id']:row for row in children}))
        self.rows.update(copy.deepcopy({row['slice_id']:row for row in children}))

    def audit_loop(self,plan,children):
        from plan_audit_orders import after_loop
        source=after_loop(dict(plan,slices=[self.source_rows[row['slice_id']] for row in plan['slices']]),children)
        self.source_rows=copy.deepcopy({row['slice_id']:row for row in source['slices']})
        result=after_loop(plan,children)
        self.rows=copy.deepcopy({row['slice_id']:row for row in result['slices']})
        return result

    def split(self,provider,parent,children):
        self.parent(parent)
        if not all(provider.pure_split(child) for child in children):raise ValueError('pure construction source refused')
        self.source_rows.update(copy.deepcopy({row['slice_id']:row for row in children}))
        self.rows.update(copy.deepcopy({row['slice_id']:row for row in children}))
        self.rows[parent['slice_id']]=dict(copy.deepcopy(parent),split_children=sorted(row['slice_id'] for row in children))


def parent_scope(provider,parent):
    if parent.get('scope_resolution_problem'):raise ValueError(parent['scope_resolution_problem'])
    if 'scope_measurement' not in parent:return
    session=getattr(provider,'_scope_construction',None)
    if type(session) is _Construction:return session.parent(parent)
    from .task_context import verified_row
    canonical=verified_row(provider,parent['slice_id'],parent['scope_measurement']['base'])
    compared=parent
    if 'split_children' not in parent and 'split_children' in canonical:
        compared=dict(parent,split_children=canonical['split_children'])
    if canonical!=compared:raise ValueError('pure parent lacks current canonical scope authority')
