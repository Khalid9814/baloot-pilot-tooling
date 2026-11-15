"""Reserved scope stage with the same three-attempt/backoff policy as packet remedies."""
import json
import os
import re
import subprocess
import sys
import time
import uuid
from typing import NamedTuple
from pathlib import Path
from .contract import required,encoded,sha
from .configuration import child_options


def source_identity(plan,slice_,a,base):
    from .context import provider as source_provider,owner_constraint
    from .provenance import snapshot,descriptors
    from agreement_producer_parts.task_context import measurement_source,_verified
    provider=source_provider(plan,a)
    current,_,_=_verified(provider,slice_['slice_id'],base,pending=True)
    if current!=slice_:raise ValueError('scope transport source differs from current approved row')
    row,effective,view,_=measurement_source(provider,slice_['slice_id'],base)
    return dict(source_sha256=effective['_source_sha256'],slice_sha256=sha(encoded(row)),
                owner_scope=owner_constraint(row,view),primary_sources=descriptors(snapshot(row,view,base)))


def completed(plan,slice_,a,base,expected):
    from .context import provider as source_provider
    provider=source_provider(plan,a)
    from .authority import unchanged
    with unchanged(provider,base=base):
        return _completed(provider,slice_,base,expected)


def _completed(provider,slice_,base,expected):
    from .context import owner_constraint
    from .provenance import snapshot,descriptors
    from agreement_producer_parts.task_context import verified_row,measurement_source
    current=verified_row(provider,slice_['slice_id'],base)
    metadata=current.get('scope_measurement')
    if not metadata or metadata['base']!=base:raise ValueError('installed measurement base differs or is absent')
    row,effective,view,_=measurement_source(provider,slice_['slice_id'],base)
    actual=dict(source_sha256=effective['_source_sha256'],slice_sha256=sha(encoded(row)),
                owner_scope=owner_constraint(row,view),primary_sources=descriptors(snapshot(row,view,base)))
    if actual!=expected:raise ValueError('installed measurement source changed during child transport')
    current_base=provider.git('rev-parse','origin/main^{commit}')
    if current_base.returncode or current_base.stdout.strip()!=base:
        raise ValueError('trusted current base changed during scope child transport')
    return metadata


def partition_wait(a,plan,slice_,base,expected,transport,finished):
    from .waiting import consume
    from .context import provider as source_provider,owner_constraint
    from .provenance import snapshot,descriptors
    from .authority import source as current_source,unchanged
    from .contract import record_artifact,validate_record,verify_payload
    from .partitions import affected,unique
    from agreement_producer_parts.task_context import measurement_source
    wait=consume(a.state,slice_['slice_id'],transport['input_sha256'],transport['child_nonce'],transport['started'],finished,partition=True)
    provider=source_provider(plan,a)
    with unchanged(provider,base=base):
        row,effective,view,previous=measurement_source(provider,slice_['slice_id'],base)
        actual=dict(source_sha256=effective['_source_sha256'],slice_sha256=sha(encoded(row)),
                    owner_scope=owner_constraint(row,view),primary_sources=descriptors(snapshot(row,view,base)))
        if actual!=expected:raise ValueError('pending partition source identity changed')
        pending=record_artifact(view,wait['pending'])
        if (pending.get('version')!=1 or pending.get('kind')!='SCOPE_PARTITION_PENDING' or
                pending.get('slice_id')!=slice_['slice_id'] or pending.get('previous_sha256')!=previous or
                pending['previous']['evidence_sha256']!=previous):
            raise ValueError('pending partition identity or active wrapper differs')
        record_artifact(view,pending['previous'])
        if not pending['partitions'] or affected(view,slice_['slice_id'])!=unique(record_artifact(view,p) for p in pending['partitions']):
            raise ValueError('pending partition closure differs')
        record=record_artifact(view,pending['record'])
        if set(record)!={'proposal','reviews'}:raise ValueError('pending proof cannot supply partition authority')
        payload,_=validate_record(effective,row,record,view)
        if payload['base']!=base:raise ValueError('pending partition measurement base differs')
        current,digest=current_source(effective,row,provider,base)
        if digest!=previous:raise ValueError('pending partition wrapper changed during verification')
        verify_payload(effective,row,payload,current)
        from .provenance import verify as verify_primary
        if affected(current,slice_['slice_id'])!=unique(record_artifact(current,p) for p in pending['partitions']):
            raise ValueError('pending partition closure changed during full verification')
        verify_primary(row,payload,current)
        current_base=provider.git('rev-parse','origin/main^{commit}')
        if current_base.returncode or current_base.stdout.strip()!=base:raise ValueError('pending partition base changed')
    return wait


def child_command(a,sid,base,options,fd,*,reconcile=False):
    command=[sys.executable,str(a.root/'sup/plan-scope.py'),'--measure-slice',sid,'--base',base,
             '--reservation-fd',str(fd),*options]
    from agreement_producer_parts.input_context import chooser_arguments
    command+=chooser_arguments(a)
    if reconcile:command+=['--reconcile-only']
    for key in ('plan','state','repo','completions'):command+=['--'+key,str(getattr(a,key))]
    env=dict(os.environ,PILOT_ROOT=str(a.root),PILOT_REPO=str(a.repo),
             BALOOT_STATE=str(a.state),PILOT_ISOLATION_STATE=str(a.state))
    return command,env


class DispatchResult(NamedTuple):
    acted: bool
    rc: int


def before_packet(slice_,a,fd,run_child,log,load_allowed,*,plan):
    """Retain the established direct caller's integer/None result contract."""
    result=scan_packet(slice_,a,fd,run_child,log,load_allowed,plan=plan)
    return None if result is None else result.rc


def scan_packet(slice_,a,fd,run_child,log,load_allowed,*,plan):
    from .admission import lease
    from .phases import Deferred
    if not (required(slice_) or slice_.get('scope_measurement')) or slice_.get('kind')!='PR' or slice_.get('status') not in ('TODO','QUEUED'):
        return None
    try:
        with lease(a.state,slice_['slice_id'],fd):
            return reserved_packet(slice_,a,fd,run_child,log,load_allowed,plan=plan)
    except Deferred as error:
        log(a.root,slice_['slice_id'],'SCOPE_MEASUREMENT deferred '+str(error))
        return DispatchResult(False,0)


def reserved_packet(slice_,a,fd,run_child,log,load_allowed,*,plan):
    """Caller holds authoritative-host global reservation throughout child lifetime."""
    if not (required(slice_) or slice_.get('scope_measurement')) or slice_.get('kind')!='PR' or slice_.get('status') not in ('TODO','QUEUED'):
        return None
    from plan_remedy import retry_number,retry_alert,atomic_json,clear_deferral
    base=subprocess.check_output(
        ['git','-C',str(a.repo),'rev-parse','origin/main^{commit}'],text=True,timeout=30).strip()
    if not re.fullmatch('[0-9a-f]{40}',base) or getattr(a,'base',None) not in (None,base):
        raise ValueError('scope measurement needs trusted current exact base')
    sid=slice_['slice_id']
    from .admission import capacity
    capacity(a.root,a.state,sid,load_allowed)
    from .storage import regular_directory
    directory=regular_directory(Path(a.state)/'plan-remedy-attempts')
    identity=dict(slice=slice_,request='SCOPE_MEASUREMENT',base=base)
    error=None
    try:
        identity['source']=source_identity(plan,slice_,a,base)
        if slice_.get('scope_measurement',{}).get('base')==base:
            completed(plan,slice_,a,base,identity['source'])
            return None  # Verified current completion: no transport or model.
        options=child_options(a)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        options=[];error=str(exc);identity['preparation_error']=error
    guard=directory/(sha(encoded(identity))+'.json')
    from .generation import current as generation
    tooling=dict(scope_generation=generation())
    identity.update(tooling=tooling,options=options)
    receipt=directory/(sha(encoded(identity))+'.json')
    from agreement_sources import read_regular
    if guard.is_symlink() or receipt.is_symlink():raise ValueError('symlinked scope transport receipt')
    semantic=json.loads(read_regular(directory,guard.name)) if guard.exists() else {}
    prior=json.loads(read_regular(directory,receipt.name)) if receipt.exists() else semantic
    if semantic.get('status')=='semantic-refusal':
        from .refusal import consume as refusal
        refusal(a,plan,slice_,base,identity['source'],semantic.get('semantic_transport',semantic),semantic['finished'])
        prior=semantic
    if prior.get('status')=='failed' and prior.get('tooling')!=tooling:prior={}
    now=time.time()
    if prior.get('status')=='partition-waiting':
        due=prior.get('next_due');checked=prior.get('last_partition_check',prior['finished'])
        import math
        if (type(due) not in (int,float) or type(checked) not in (int,float) or
                not math.isfinite(due) or not math.isfinite(checked) or not checked<due<=checked+180):
            raise ValueError('invalid persisted partition wait deadline')
        if now<due:return DispatchResult(False,0)
        partition_wait(a,plan,slice_,base,identity['source'],prior,prior['finished'])
        prior.update(next_due=now+60,last_partition_check=now)
        for path in (guard,receipt):atomic_json(path,prior)
        log(a.root,sid,'SCOPE_MEASUREMENT awaiting verified supervisor partition reconciliation')
        return DispatchResult(False,0)  # Recheck only; no model/child/attempt.
    if prior.get('status')=='waiting':
        due=prior.get('next_due')
        if not isinstance(due,(int,float)) or not prior.get('finished',now)<=due<=prior.get('finished',now)+180:
            raise ValueError('invalid persisted scope wait deadline')
        if now<due:return DispatchResult(False,0)
        attempt=prior['attempt']  # Continuing a proven wait spends no new transport attempt.
    else:attempt=retry_number(prior,now)
    if attempt is None:
        retry_alert(a.state,sid,'SCOPE_MEASUREMENT',prior)
        acted=False
        # Even an exhausted unknown outcome may already have a complete proof.
        # Reconciliation child is incapable of starting a fresh phase/model.
        if prior.get('status') in ('failed','running') and error is None and now-prior.get('last_reconciliation',0)>=60:
            command,env=child_command(a,sid,base,options,fd,reconcile=True)
            reconciliation=dict(child_nonce=uuid.uuid4().hex,input_sha256=sha(encoded(identity)),started=time.time())
            command+=['--attempt-binding',reconciliation['input_sha256'],'--attempt-nonce',reconciliation['child_nonce']]
            reconciled=1;refused=None;pending=None;acted=True
            try:
                reconciled=run_child(command,env,fd,a.root,sid,60)
                if reconciled==0:
                    reconciled=1;completed(plan,slice_,a,base,identity['source']);reconciled=0
                elif reconciled==76:
                    pending=partition_wait(a,plan,slice_,base,identity['source'],reconciliation,time.time())
                elif reconciled==2:
                    from .refusal import consume as refusal
                    refused=refusal(a,plan,slice_,base,identity['source'],reconciliation,time.time())
            except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,InterruptedError) as exc:
                log(a.root,sid,'SCOPE_MEASUREMENT RECONCILE ERROR '+str(exc))
            prior.update(last_reconciliation=time.time(),reconciliation_rc=reconciled)
            if reconciled==0:prior.update(status='succeeded',rc=0,finished=time.time())
            if pending:prior.update(reconciliation,status='partition-waiting',rc=76,finished=time.time(),wait_receipt=pending,next_due=time.time()+60)
            if refused:prior.update(status='semantic-refusal',rc=2,finished=time.time(),semantic_receipt=refused,semantic_transport=reconciliation)
            for path in (guard,receipt):atomic_json(path,prior)
            retry_alert(a.state,sid,'SCOPE_MEASUREMENT',prior)
        log(a.root,sid,'SCOPE_MEASUREMENT deferred '+str(prior.get('status')))
        return DispatchResult(acted,0)
    nonce=uuid.uuid4().hex
    record=dict(child_nonce=nonce,slice_id=sid,request='SCOPE_MEASUREMENT',input_sha256=sha(encoded(identity)),
                status='running',pid=os.getpid(),started=time.time(),attempt=attempt,tooling=tooling)
    for path in (guard,receipt):atomic_json(path,record)
    clear_deferral(a.state,sid,'AGREEMENT')
    rc=1
    try:
        if error:raise ValueError(error)
        command,env=child_command(a,sid,base,options,fd)
        command+=['--attempt-binding',record['input_sha256'],'--attempt-nonce',nonce]
        log(a.root,sid,'SCOPE_MEASUREMENT EXEC '+json.dumps(command))
        rc=run_child(command,env,fd,a.root,sid,3700)
        if rc==0:
            rc=1  # process success alone never completes the stage
            completed(plan,slice_,a,base,identity['source'])
            rc=0
    except (OSError,ValueError,subprocess.SubprocessError,InterruptedError) as exc:
        log(a.root,sid,'SCOPE_MEASUREMENT ERROR '+str(exc))
    finally:
        finished=time.time();waiting=None;refused=None;pending=None
        if rc==76:
            try:pending=partition_wait(a,plan,slice_,base,identity['source'],record,finished)
            except (OSError,ValueError,KeyError,TypeError) as error:record['partition_error']=str(error)
        if rc==75:
            from .waiting import consume
            try:waiting=consume(a.state,sid,record['input_sha256'],nonce,record['started'],finished)
            except (OSError,ValueError,TypeError):pass  # rc75 alone remains a failed transport.
        if rc==2:
            from .refusal import consume as refusal
            try:refused=refusal(a,plan,slice_,base,identity['source'],record,finished)
            except (OSError,ValueError,KeyError,TypeError) as error:
                record['refusal_error']=str(error)  # rc2 alone proves no semantic dispute.
        record.update(status='partition-waiting' if pending else 'waiting' if waiting else 'succeeded' if rc==0 else 'semantic-refusal' if refused else 'failed',rc=rc,finished=finished)
        if pending:record.update(wait_receipt=pending,next_due=finished+60)
        if refused:record['semantic_receipt']=refused
        if waiting:record.update(wait_receipt=waiting,next_due=max(finished+1,waiting['next_due']))
        for path in (guard,receipt):atomic_json(path,record)
        retry_alert(a.state,sid,'SCOPE_MEASUREMENT',record)
        log(a.root,sid,'SCOPE_MEASUREMENT RESULT rc='+str(rc))
    return DispatchResult(True,rc)
