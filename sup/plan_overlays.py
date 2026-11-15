"""Apply reviewed on-demand mini-replans in memory; never rewrite approved v53."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import copy
import json
import math
import re
from plan_records import artifact


def load_effective(path,state,repo,completions,*,context=None):
    """Resolve downstream identities through the chooser's reviewed overlays."""
    import importlib.util
    from pathlib import Path
    from plan_evidence import Provider
    from plan_records import read_records
    from plan_completion import identity_ids
    spec=importlib.util.spec_from_file_location('plan_identity_loader',Path(__file__).with_name('plan-next.py'))
    loader=importlib.util.module_from_spec(spec);spec.loader.exec_module(loader)
    plan=loader.load_plan(path)
    provider=Provider(plan,state,repo,merged=[],open_prs=[])
    bound=bind_sources(provider,path,completions,context=context)
    source=Path(completions)
    text=provider.file(source,missing=b'').decode() if bound else (source.read_text() if source.exists() else '')
    records=read_records(text,identity_ids(plan,provider))
    return apply(plan,records,provider)



def bind_sources(provider,path,completions,*,context=None):
    """Capture the loader's actual inputs on every downstream consuming Provider."""
    from pathlib import Path
    from plan_evidence import TASKS
    bound=context is not None or measured(getattr(provider,'scope_proposals',lambda:[])(),provider)
    if bound:
        import os
        from agreement_producer_parts.input_context import bind
        # Preserve the default Provider Owner/source channel for old call sites.
        # Actual loader arguments, not optional/default route names, bind its IO.
        tasks=Path(path).parent if context is not None else Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))
        selected=dict(context or {},plan=Path(path),completions=Path(completions))
        bind(provider,tasks,context=selected)
    return bound


def measured(scopes,provider):
    from scope_production.contract import record_artifact
    for record in scopes:
        try:
            if record_artifact(provider,record['proposal']).get('kind')=='SCOPE_MEASUREMENT':return True
        except (ValueError,KeyError,TypeError,OSError):pass  # Full application retains unresolved diagnostics.
    return False


def apply(plan,records,provider):
    from agreement_producer_parts.generated_lineage import _Construction
    scopes=list(getattr(provider,'scope_proposals',lambda:[])())
    previous=getattr(provider,'_scope_construction',None)
    session=previous if type(previous) is _Construction else _Construction(plan,provider) if measured(scopes,provider) else None
    if session is not None:provider._scope_construction=session
    try:return _apply(plan,records,provider,scopes,session)
    finally:
        if previous is None:provider.__dict__.pop('_scope_construction',None)
        else:provider._scope_construction=previous


def _apply(plan,records,provider,scopes,session):
    from plan_completion import Completion,identity_ids
    from plan_scope_resolution import apply_scopes
    from scope_production.overlays import record_id,scoped
    pending_scopes=list(scopes)
    def apply_ready(value):
        nonlocal pending_scopes
        known={row['slice_id'] for row in value['slices']}
        ready=[r for r in pending_scopes if record_id(r,provider) in known]
        pending_scopes=[r for r in pending_scopes if record_id(r,provider) not in known]
        if not ready:return value,False
        return (session.scopes(value,provider,ready) if session else scoped(value,provider,ready)),True
    result=copy.deepcopy(plan);applied=set()
    from plan_amendment import apply_amendment
    for amendment in getattr(provider,'amendment_proposals',lambda:[])():
        try:result=session.amendment(result,provider,amendment) if session else apply_amendment(result,amendment,provider)
        except (ValueError,KeyError,TypeError,OSError) as exc:
            # Preserve every original edge; an unresolved optional amendment
            # must not disable independent queues or unrelated plan work.
            result.setdefault('amendment_problems',[]).append(str(exc))
    # Scope source citations include acceptance: validate against the approved
    # current amendment before consuming the scope proof, not an obsolete row.
    result,_=apply_ready(result)
    while True:
        # Reparse exact source as identities become known; never normalize away
        # malformed columns/CSV or their contagious per-slice invalidity.
        from plan_records import revalidate_records
        provider.plan=result
        records=revalidate_records(records,identity_ids(result,provider))
        engine=Completion(result,records,provider);changed=False
        latest={}
        for row in records:
            if row.get('kind')=='MINI-REPLAN-APPROVED' and not row.get('invalid'):latest[row['sid']]=row
        for gen,row in latest.items():
            if gen in applied or gen not in engine.slices or row['outcome']!='PASS':continue
            payload=artifact(row,provider.read);children=payload.get('slices',[])
            if not isinstance(children,list) or not children:continue
            existing=set(engine.slices);orders={s['order'] for s in result['slices']};ids=set()
            for child in children:
                sid=child.get('slice_id');order=child.get('order')
                if (not isinstance(sid,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',sid) or sid in existing|ids or
                    type(order) not in (int,float) or not math.isfinite(order) or order in orders or
                    child.get('kind') not in ('PR','CHECK','OWNER') or
                    (child.get('mini_replan') or child.get('generated_by'))!=gen or not engine.generated(child)):
                    raise ValueError('unapproved/edited/duplicate mini-replan child: '+str(sid))
                ids.add(sid);orders.add(order)
            # Census-generated orders are fixed thousandths. Audit-loop orders are
            # checked against the plan's specific micro-step formula below.
            if not gen.startswith('LR130-'):
                base=engine.slices[gen]['order']
                if any(c['order']!=base+(i+1)/1000 for i,c in enumerate(children)):
                    raise ValueError('census mini-replan order mismatch')
            else:
                for child in children:
                    source=child.get('generated_by','')
                    if re.fullmatch(r'LR130-REMEDIATE-[23]',source):
                        parent=next((x for x in children if x['slice_id']==source),None)
                        if not parent or not parent['order']<child['order']<parent['order']+0.0001:
                            raise ValueError('audit fix outside its remediation/re-audit interval')
                for child in children:
                    m=re.fullmatch(r'LR130-REMEDIATE-([23])',child['slice_id'])
                    if m:
                        n=int(m[1]);previous='LR130-REAUDIT' if n==2 else 'LR130-REAUDIT-'+str(n-1)
                        expected=engine.slices[previous]['order']+n/1000+0.0001
                        successor=next((x for x in children if x['slice_id']=='LR130-REAUDIT-'+str(n)),None)
                        if child['order']!=expected or not successor or successor['order']!=expected+0.0001:
                            raise ValueError('audit loop order mismatch')
            if session:session.mini(engine,children)
            result['slices']+=copy.deepcopy(children);applied.add(gen);changed=True
            if any(re.fullmatch(r'LR130-REAUDIT-[23]',c['slice_id']) for c in children):
                from plan_audit_orders import after_loop
                # Items were added above; after_loop supplies the documented GO/post-GO reorder.
                prior=dict(result,slices=[s for s in result['slices'] if s['slice_id'] not in ids])
                result=session.audit_loop(prior,children) if session else after_loop(prior,children)
        result,scope_progress=apply_ready(result);changed=changed or scope_progress
        pending_parents=[]
        for proposal in getattr(provider,'split_proposals',lambda:[])():
            # Mini-replans and earlier subdivisions may have added this parent.
            provider.plan=result
            engine=Completion(result,records,provider)
            children=proposal.get('children',[]);parent=proposal.get('parent')
            if not children:raise ValueError('split proposal has no parent/children')
            if parent not in engine.slices:
                pending_parents.append(parent);continue
            ids={c['slice_id'] for c in children};existing={s['slice_id'] for s in result['slices']}
            if ids<=existing:continue
            if ids&existing or not all(provider.pure_split(c) for c in children):raise ValueError('unapproved or scope-changing pure split')
            if len(ids)!=len(children) or any(not isinstance(c.get('order'),(float,int)) for c in children):raise ValueError('invalid split children')
            orders=[s['order'] for s in result['slices']]+[c['order'] for c in children]
            if len(orders)!=len(set(orders)):raise ValueError('duplicate split order')
            if session:session.split(provider,engine.slices[parent],children)
            result['slices']+=copy.deepcopy(children)
            next(s for s in result['slices'] if s['slice_id']==parent)['split_children']=sorted(ids)
            result,_=apply_ready(result)
            changed=True
        if not changed:
            if pending_scopes:result=scoped(result,provider,pending_scopes)
            if pending_parents:
                details=result.get('scope_resolution_problems',{})
                raise ValueError('split proposal has no parent/children; unresolved scopes: '+json.dumps(details,sort_keys=True))
            return result
