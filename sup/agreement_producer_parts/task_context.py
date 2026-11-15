"""Task citations admitted by canonical reviewed plan provenance, never packet JSON."""
import copy
import hashlib
import json
from pathlib import Path


def _verified(provider, sid, base, *, pending=False):
    from agreement_sources import V53_FILE, V53_SHA256, verified
    from agreement_inputs import APPROVAL
    from agreement_producer_parts.source_routes import KEY
    from plan_owner import Owner
    from plan_overlays import apply
    from plan_completion import Completion
    from plan_records import read_records
    from plan_scope import effective_expected_files
    routes=json.loads(provider.inputs[KEY])
    raw=verified(provider.file(Path(routes['tasks'])/V53_FILE),V53_SHA256)
    if provider.file(Path(routes['plan'])) != raw:
        raise ValueError('task context source plan differs from approved original bytes')
    original=json.loads(raw);original['_source_sha256']=hashlib.sha256(raw).hexdigest()
    # Copy the transport instance, including Replay's snapshot reader. Domain
    # methods bind to this fresh canonical plan; the candidate plan is ignored.
    view=copy.copy(provider);view.plan=original;view.memo={}
    current=provider.owner
    view.owner=Owner(original,current.ledger,current.chain,expected_head=current.expected_head,
                     state=provider.state,read_file=provider.file)
    view.queue_tasks=lambda:{}  # candidate packets provide no child/source authority
    approval=view.owner.block(APPROVAL)
    if 'OWNER chat PLAN-APPROVAL v53 ' not in approval or original['_source_sha256'] not in approval:
        raise ValueError('task context lacks exact original plan approval')
    view.owner.current('PLAN-APPROVAL',{},approval,{})
    text=provider.file(Path(routes['completions']),missing=b'').decode()
    known={s['slice_id'] for s in original['slices']}|set(original.get('ext_sources',{}))
    from agreement_producer_parts.generated_lineage import _Construction
    view._scope_construction=_Construction(original,view)
    effective=apply(original,read_records(text,known),view)
    rows=[s for s in effective['slices'] if s['slice_id']==sid]
    if len(rows)!=1:raise ValueError('task context has no unique approved effective slice')
    row=rows[0];view.owner.plan=effective
    if row.get('scope_resolution_problem'):
        raise ValueError(row['scope_resolution_problem'])
    for key in ('scope_resolution','scope_measurement'):
        if row.get(key,{}).get('base',base)!=base and not (pending and key=='scope_measurement'):
            raise ValueError('task context scope base differs')
    from plan_scope import owner_expected_files
    scope=owner_expected_files(row,view.owner) if pending else effective_expected_files(row,view.owner,base=base)
    if scope['error']:raise ValueError(scope['error'])
    # apply already verifies complete mini-replan bundles and pure subdivisions.
    # Completion retains the same current approval semantics for generated ids.
    if row.get('generated_by') or row.get('mini_replan'):
        records=read_records(text,{s['slice_id'] for s in effective['slices']}|set(effective.get('ext_sources',{})))
        if not Completion(effective,records,view).generated(row):
            raise ValueError('task context child approval is no longer current')
    return row,effective,view


def verified_row(provider,sid,base):
    return _verified(provider,sid,base)[0]


def measurement_source(provider,sid,base):
    """Internal pre-measurement authority; never skips an invalid existing record."""
    row,plan,view=_verified(provider,sid,base,pending=True)
    from plan_completion import Completion
    from plan_records import read_records
    from agreement_producer_parts.source_routes import KEY
    routes=json.loads(view.inputs[KEY])
    records=read_records(view.file(Path(routes['completions']),missing=b'').decode(),
        {s['slice_id'] for s in plan['slices']}|set(plan.get('ext_sources',{})))
    engine=Completion(plan,records,view)
    problem=engine.admission_problem(row,new_admission=True,started=set())
    if problem:raise ValueError('scope measurement admission refused: '+problem)
    if engine.done(sid):raise ValueError('scope measurement slice is already complete; rerun chooser')
    row=copy.deepcopy(row);replacement=None
    if 'scope_measurement' in row:
        path=Path(view.state)/'plan-scopes'/(sid+'.json')
        wrapper=view.inputs.get(str(path))
        if wrapper is None:raise ValueError('inherited measured scope must be renewed on its approved parent first')
        record=json.loads(wrapper)
        if record.get('proposal',{}).get('evidence_sha256')!=row['scope_measurement']['evidence_sha256']:
            raise ValueError('verified scope wrapper differs from canonical measurement')
        if view.file(path)!=wrapper:raise ValueError('verified scope wrapper changed before renewal')
        # _verified reconstructed this exact row through full current record/proof
        # validation; metadata is no longer an untrusted caller assertion here.
        metadata=row.pop('scope_measurement')
        row['expected_files']=metadata['original_expected_files']
        replacement=hashlib.sha256(wrapper).hexdigest()
    return row,plan,view,replacement


class VerifiedPrimary:
    """A code-owned verifier capability, never serialized in an input manifest."""
    def __init__(self, read, provider, sid, base):
        self.read,self.provider,self.sid,self.base=read,provider,sid,base

    def __call__(self, source, digest=None):
        if source.startswith('scope-artifact:'):
            verified_row(self.provider,self.sid,self.base)
            from scope_production.contract import read_artifact
            raw=read_artifact(self.provider,source)
            if digest is not None:
                from agreement_sources import verified
                return verified(raw,digest)
            return raw.decode()
        return self.read(source,digest) if digest is not None else self.read(source)

    def declared_task(self, source, objective, digest, raw=None):
        from agreement_sources import tasks_path, declared, verified, V53_FILE, V53_SHA256
        from agreement_inputs import citations, cited_pin
        from agreement_producer_parts.source_routes import KEY
        if KEY not in self.provider.inputs:
            # Historical providers can retain pure declarations, but may never
            # consult an unrecorded live plan to establish new child authority.
            declared(source,objective,raw,allow_live=False,
                     plan_source=lambda: verified(self.read('tasks:'+V53_FILE,V53_SHA256),V53_SHA256))
            return
        row=verified_row(self.provider,self.sid,self.base)
        path=tasks_path(source)
        if row.get('objective')!=objective:
            raise ValueError('task source not declared by the verified effective slice')
        if path==V53_FILE:
            # Root context is evidence for every canonically derived child;
            # citations(child) need not redundantly name the adopted root.
            if digest!=V53_SHA256:raise ValueError('task root context differs from the adopted plan')
            return
        if ('tasks',path) not in citations(row):
            raise ValueError('task source not declared by the verified effective slice')
        pin=cited_pin(row,path)
        if pin is not None and pin!=digest:
            raise ValueError('task source differs from the approved child citation pin')


def live(read, sid, base, plan, state, repo, tasks, owner, context):
    from plan_evidence import Provider
    from agreement_producer_parts.input_context import bind
    provider=bind(Provider(plan,state,repo,merged=[],open_prs=[]),tasks,owner,context)
    return VerifiedPrimary(read,provider,sid,base)
