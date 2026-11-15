"""Pending parent measurements and one-wrapper, supervisor-approved reconciliation."""
import copy
import json
from pathlib import Path
from .contract import encoded,sha,record_artifact,validate_record,verify_payload,PREFIX,MAX_TOTAL_BYTES
from .storage import retain,regular_directory,atomic,immutable


def unique(proposals):
    return {sha(encoded(p)):p for p in proposals}


def selected(provider,proposals):
    """Transport selection only; actual pure_split still proves every child."""
    result=list(proposals)
    def apply(record,depth=0):
        if depth>32:raise ValueError('scope partition history exceeds bounded depth')
        reconciliation=record.get('partition_reconciliation')
        if reconciliation is None:return
        prior=record_artifact(provider,reconciliation['previous'])
        apply(prior,depth+1)
        for item in reconciliation['replacements']:
            old=record_artifact(provider,item['previous'])
            digest=sha(encoded(old));matches=[i for i,p in enumerate(result) if sha(encoded(p))==digest]
            if not matches:raise ValueError('retained partition differs from exact reconciliation history')
            if not item['proposal'].get('children') or not all(c.get('scope_measurement') for c in item['proposal']['children']):
                raise ValueError('reconciled partition must inherit measured parent authority')
            for index in matches:result[index]=item['proposal']
    for record in provider.scope_proposals():
        if isinstance(record,dict) and 'partition_reconciliation' in record:apply(record)
    return result


def proposal(provider,child):
    matches=unique(p for p in provider.split_proposals() if any(c.get('slice_id')==child['slice_id'] for c in p.get('children',[])))
    if len(matches)!=1:raise ValueError('pure child needs one selected exact partition')
    return next(iter(matches.values()))


def validate_history(plan,row,record,provider,payload,metadata,depth):
    reconciliation=record.get('partition_reconciliation')
    if reconciliation is None:return
    if depth>=32 or reconciliation.get('version')!=1:raise ValueError('invalid bounded partition reconciliation')
    previous=record_artifact(provider,reconciliation['previous'])
    validate_record(plan,row,previous,provider,_history=depth+1)
    replacements=reconciliation['replacements']
    if not isinstance(replacements,list) or not replacements:raise ValueError('empty partition reconciliation')
    seen=set();proposals=[]
    for item in replacements:
        old=record_artifact(provider,item['previous']);new=item['proposal'];digest=sha(encoded(old))
        if digest in seen:raise ValueError('duplicate partition reconciliation')
        seen.add(digest)
        receipt=record_artifact(provider,dict(evidence_url=new['supervisor_receipt']['url'],evidence_sha256=new['supervisor_receipt']['sha256']))
        if (receipt.get('replaces_partition_sha256')!=digest or new['parent']!=old['parent'] or
                sorted(c['slice_id'] for c in new['children'])!=sorted(c['slice_id'] for c in old['children'])):
            raise ValueError('supervisor reconciliation does not bind exact retained partition identities')
        proposals.append(new)
    validate_new(dict(row,expected_files=payload['expected_files'],scope_measurement=metadata),proposals,provider)



def validate_new(parent,proposals,provider):
    """Whole nested replacement proof, without granting constructed rows authority."""
    from plan_scope import effective_expected_files
    from plan_evidence import REPO
    import re
    parents={parent['slice_id']:parent};remaining=list(proposals);seen=set()
    varying={'slice_id','order','expected_files','title','size','split_children'}
    while remaining:
        ready=[p for p in remaining if p['parent'] in parents]
        if not ready:raise ValueError('orphan or cyclic partition reconciliation')
        for proposal_ in ready:
            parent=parents[proposal_['parent']];children=proposal_['children'];ref=proposal_['supervisor_receipt']
            if parent['slice_id'] in seen or not children:raise ValueError('duplicate or empty reconciled partition')
            seen.add(parent['slice_id'])
            if (proposal_.get('objective')!=parent['objective'] or not isinstance(ref,dict) or
                    not re.fullmatch(r'https://github.com/'+REPO+r'/issues/1527#issuecomment-[0-9]+',ref.get('url',''))):
                raise ValueError('reconciled partition source or supervisor reference differs')
            receipt=record_artifact(provider,dict(evidence_url=ref['url'],evidence_sha256=ref['sha256']))
            if (receipt.get('kind')!='PURE_SPLIT' or receipt.get('author',{}).get('role')!='supervisor' or
                    receipt.get('parent')!=proposal_['parent'] or receipt.get('children')!=children or
                    receipt.get('objective')!=parent['objective'] or
                    {a.get('agent') for a in receipt.get('assents',[]) if a.get('assent')=='AGREE'}!={'Claude','Codex'}):
                raise ValueError('reconciled partition lacks exact supervisor receipt and dual assent')
            for child in children:
                if (child['slice_id'] in parents or 'split_children' in child or set(child)-set(parent)-varying or
                        any(child.get(k)!=v for k,v in parent.items() if k not in varying)):
                    raise ValueError('reconciled pure partition changes parent authority')
                parents[child['slice_id']]=child
            scopes=[effective_expected_files(row,getattr(provider,'owner',None)) for row in [parent,*children]]
            if (any(s['error'] or not s['expected_files'] for s in scopes) or
                    set().union(*(set(s['expected_files']) for s in scopes[1:]))!=set(scopes[0]['expected_files'])):
                raise ValueError('reconciled pure partition union differs')
            remaining.remove(proposal_)

def affected(provider,sid):
    proposals=unique(provider.split_proposals());parents={sid};result={}
    while True:
        added={k:p for k,p in proposals.items() if p['parent'] in parents and k not in result}
        if not added:return result
        result.update(added);parents.update(c['slice_id'] for p in added.values() for c in p['children'])



def retain_wrapper(state,raw):
    if len(raw)>MAX_TOTAL_BYTES:raise ValueError('retained scope wrapper exceeds byte budget')
    digest=sha(raw);directory=regular_directory(Path(state)/'plan-scope-artifacts')
    immutable(directory/(digest+'.json'),raw)
    return dict(evidence_url=PREFIX+digest,evidence_sha256=digest)


def stage(provider,source,record,previous):
    parent=next(row for row in provider.plan['slices'] if row['slice_id']==source['slice_id'])
    if not parent.get('split_children'):return None
    old=provider.file(Path(provider.state)/'plan-scopes'/(source['slice_id']+'.json'))
    if sha(old)!=previous:raise ValueError('partition renewal previous wrapper changed')
    pending=dict(version=1,kind='SCOPE_PARTITION_PENDING',slice_id=source['slice_id'],
        previous_sha256=previous,previous=retain_wrapper(provider.state,old),record=retain(provider.state,record),
        partitions=[retain(provider.state,p) for p in affected(provider,source['slice_id']).values()])
    if not pending['partitions']:raise ValueError('split parent has no verified retained partitions')
    return retain(provider.state,pending)


def reconcile(plan,source,provider,pending_ref,supervisor_receipts):
    """Supported activation API; callers supply new real supervisor receipts."""
    from .authority import source as current_source,unchanged
    pending=record_artifact(provider,pending_ref)
    if pending.get('version')!=1 or pending.get('kind')!='SCOPE_PARTITION_PENDING' or pending.get('slice_id')!=source['slice_id']:
        raise ValueError('pending partition identity differs')
    record=record_artifact(provider,pending['record'])
    if set(record)!={'proposal','reviews'}:raise ValueError('pending measurement cannot supply partition authority')
    payload=record_artifact(provider,record['proposal']);base=payload['base']
    previous=pending['previous_sha256'];old=record_artifact(provider,pending['previous'])
    if pending['previous']['evidence_sha256']!=previous:raise ValueError('pending wrapper exact-byte digest differs')
    retained=unique(record_artifact(provider,ref) for ref in pending['partitions'])
    replacements=[];seen=set()
    for ref in supervisor_receipts:
        receipt=record_artifact(provider,ref);digest=receipt.get('replaces_partition_sha256')
        if digest not in retained or digest in seen:raise ValueError('reconciliation requires each exact affected partition once')
        seen.add(digest)
        proposal_=dict(parent=receipt['parent'],objective=receipt['objective'],children=receipt['children'],
            supervisor_receipt=dict(url=ref['evidence_url'],sha256=ref['evidence_sha256']))
        replacements.append(dict(previous=retain(provider.state,retained[digest]),proposal=proposal_))
    if seen!=set(retained):raise ValueError('nested partition reconciliation is incomplete')
    replacements.sort(key=lambda item:item['previous']['evidence_sha256'])
    candidate=dict(record,partition_reconciliation=dict(version=1,previous=pending['previous'],replacements=replacements))
    raw=encoded(candidate)
    if len(raw)>MAX_TOTAL_BYTES:raise ValueError('reconciled wrapper exceeds byte budget')
    directory=regular_directory(Path(provider.state)/'plan-scopes');path=directory/(source['slice_id']+'.json')
    def current():
        view,digest=current_source(plan,source,provider,base)
        if digest!=previous or json.loads(view.file(path))!=old:raise ValueError('pending parent wrapper is no longer current')
        if affected(view,source['slice_id'])!=retained:
            raise ValueError('pending retained partition closure changed')
        validate_record(plan,source,candidate,view)
        # Full proof verification may outlive the authority/source snapshot.
        # Reconstruct and recheck primary bytes after its last return.
        view,digest=current_source(plan,source,provider,base)
        if digest!=previous:raise ValueError('parent wrapper changed during reconciliation proof')
        verify_payload(plan,source,payload,view)
        from .provenance import verify as verify_primary
        verify_primary(source,payload,view)
        return view
    def installed():
        if provider.file(path)!=raw:return None
        with unchanged(provider,base=base):
            checked,digest=current_source(plan,source,provider,base)
            if digest!=sha(raw):raise ValueError('reconciled wrapper changed during idempotent verification')
            _,metadata=validate_record(plan,source,candidate,checked)
            return dict(status='installed',slice_id=source['slice_id'],**metadata)
    existing=installed()
    if existing:return existing
    current()
    import fcntl
    lockpath=directory/'.lock'
    if lockpath.is_symlink():raise ValueError('symlinked scope install mutex')
    with lockpath.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        existing=installed()
        if existing:return existing
        with unchanged(provider,base=base):
            view=current();preview=copy.copy(view);preview.inputs=dict(view.inputs)
            original_file=view.file
            def file(member,*args,**kwargs):
                value=raw if Path(member)==path else original_file(member,*args,**kwargs)
                preview.inputs[str(member)]=value;return value
            preview.file=file
            from agreement_producer_parts.task_context import measurement_source
            rebuilt,effective,checked,digest=measurement_source(preview,source['slice_id'],base)
            if rebuilt!=source or digest!=sha(raw):raise ValueError('reconciled candidate source differs')
            # Full reconstruction proves every nested pure receipt against its
            # current parent, exact fields/union and current Owner/root/MINI.
            verify_payload(plan,source,payload,checked);current()
            if sha(provider.file(path))!=previous:raise ValueError('parent wrapper changed before atomic reconciliation')
        # Exit the source/Owner guard before committing the sole active wrapper.
        if sha(provider.file(path))!=previous:raise ValueError('parent wrapper changed before atomic reconciliation')
        atomic(path,raw)
        with unchanged(provider,base=base):
            checked,digest=current_source(plan,source,provider,base)
            if digest!=sha(raw):raise ValueError('reconciled scope changed during final verification')
            _,metadata=validate_record(plan,source,candidate,checked)
            return dict(status='installed',slice_id=source['slice_id'],**metadata)
