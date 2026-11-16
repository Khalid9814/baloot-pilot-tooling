"""Actual task publishers register before GO; unknown execution retains custody."""
import ipaddress
import hashlib
import math
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import time
import uuid
import psutil
from . import records
from repair_lifecycle.records import digest


def authenticated_worker_peer():
    """Return the peer address set by sshd for this authenticated session."""
    value=os.environ.get('SSH_CONNECTION','').split()
    if len(value)!=4:
        raise ValueError('authenticated worker SSH session required')
    try:
        peer=ipaddress.ip_address(value[0]);local=ipaddress.ip_address(value[2])
        remote_port=int(value[1]);local_port=int(value[3])
    except ValueError as error:
        raise ValueError('invalid authenticated worker SSH session') from error
    if (peer.is_unspecified or peer.is_loopback or local.is_unspecified or
            not 1<=remote_port<=65535 or not 1<=local_port<=65535):
        raise ValueError('nonlocal authenticated worker SSH peer required')
    return dict(peer=str(peer),local=str(local),local_port=local_port)


def worker_projection_holder(state,row,pr,claim,slot):
    from . import projections
    if type(slot) is not int or slot<=0:raise ValueError('exact worker slot required')
    if pr is not None:
        holder=projections.actor_context(state,pr,'sknana',claim['pid'],claim['generation'],slot)
        # The worker receives canonical packet custody over this authenticated
        # SSH response; it need not possess the original reservation's slot file.
        return dict(holder,packet=row['packet'])
    if row.get('host')!='sknana' or claim is not None:
        raise ValueError('unbound worker Task context required')
    return dict(records.context(row),packet=row['packet'],packet_sha256=records.packet(row),claim=None,
                slot=slot,pr=row.get('pr'))


def worker_remote_begin(state,context,kind,pr,claim,slot,spec):
    """Reserve a worker effect against one authenticated SSH origin."""
    if kind not in {'projection','publish','create','admission','bind-locks','writer'}:
        raise ValueError('typed remote Task effect required')
    peer=authenticated_worker_peer()
    row=authorize(state,context,pr,claim,observe_actor=False)
    if row is None:raise ValueError('associated Task required for worker effect')
    holder=worker_projection_holder(state,row,pr,claim,slot)
    mode=None;paths=[]
    if kind=='projection':
        if (not isinstance(spec,dict) or set(spec)!={'mode','paths'} or
                spec.get('mode') not in ('capture','working') or
                not isinstance(spec.get('paths'),list) or not 1<=len(spec['paths'])<=64 or
                any(not isinstance(name,str) for name in spec['paths']) or
                len(set(spec['paths']))!=len(spec['paths'])):
            raise ValueError('bounded worker projection specification required')
        mode=spec['mode'];paths=list(spec['paths'])
        from . import worker_projections
        for name in paths:worker_projections.allowed(name,holder)
        if mode=='working' and (pr is None or paths!=['working-'+str(pr)]):
            raise ValueError('exact bound worker working projection required')
        if mode=='capture' and holder.get('handoff') is not None:
            raise ValueError('projection handoff requires working operation')
    elif spec is not None:
        raise ValueError('non-projection Task effect cannot carry projection specification')
    publication=uuid.uuid4().hex;token=secrets.token_hex(32)
    record=dict(schema='task-publication/v1',id=publication,task_code=row['task_code'],
        generation=row['generation'],packet_sha256=records.packet(row),kind=kind,pr=pr,host='sknana',
        identity={},group=None,phase='starting',claim=claim,coordinator=identity(os.getpid()),
        source_profile_sha256=row['source_profile_ref']['digest'],
        worker_session=dict(peer=peer['peer'],local=peer['local'],local_port=peer['local_port'],
                            token_sha256=hashlib.sha256(token.encode()).hexdigest()),
        worker_effect=dict(holder=holder,mode=mode,paths=paths))
    records.save(records.member(state,f'task-publications/{row["generation"]}/{publication}.json'),record)
    return dict(schema='worker-task-challenge/v1',publication_id=publication,token=token,
        source_profile_sha256=record['source_profile_sha256'],holder=holder,mode=mode,paths=paths,
        task_code=row['task_code'],generation=row['generation'],packet_sha256=record['packet_sha256'],
        pr=pr,kind=kind,worker_peer=peer['peer'])


def worker_check(state,context,pr,claim):
    """Authorize a worker claim fence over its authenticated SSH session."""
    authenticated_worker_peer()
    row=authorize(state,context,pr,claim,observe_actor=False)
    if pr is None:
        if claim is not None or row.get('host')!='sknana':
            raise ValueError('authenticated unbound worker Task holder required')
    elif claim is None or claim.get('host')!='sknana':
        raise ValueError('authenticated worker Task claim required')
    return row


def worker_enclosing_go(state,pr,lease,reference):
    """Verify nested lease custody against its exact enclosing worker GO."""
    if (not isinstance(reference,dict) or set(reference)!={'publication_id','run_custody_id',
            'settlement_token','worker_peer'}):
        raise ValueError('authenticated enclosing worker GO reference required')
    publication=reference['publication_id'];custody=reference['run_custody_id']
    token=reference['settlement_token'];peer=authenticated_worker_peer()
    if (not re.fullmatch('[0-9a-f]{32}',str(publication)) or
            not re.fullmatch('[0-9a-f]{64}',str(custody)) or
            not re.fullmatch('[0-9a-f]{64}',str(token)) or
            reference.get('worker_peer')!=peer['peer']):
        raise ValueError('enclosing worker GO session identity differs')
    row=authorize(state,None,pr,lease,observe_actor=False)
    path=records.member(state,f'task-publications/{row["generation"]}/{publication}.json')
    record=records.load(path,65536)
    go=records.load(records.member(state,'.task-close/task-effect-go/'+publication+'.json'))
    session=record.get('worker_session') if isinstance(record,dict) else None
    token_sha=hashlib.sha256(token.encode()).hexdigest()
    if (not isinstance(record,dict) or record.get('phase') not in ('registered','completed') or
            record.get('task_code')!=row['task_code'] or record.get('generation')!=row['generation'] or
            record.get('packet_sha256')!=records.packet(row) or record.get('pr')!=pr or
            record.get('claim')!=lease or record.get('kind')!='publish' or record.get('host')!='sknana' or
            record.get('run_custody_id')!=custody or not isinstance(session,dict) or
            session.get('peer')!=peer['peer'] or session.get('local')!=peer['local'] or
            not secrets.compare_digest(session.get('token_sha256',''),token_sha) or
            not isinstance(go,dict) or go.get('scope')!='authenticated-worker-session/v1' or
            go.get('publication_id')!=publication or go.get('run_custody_id')!=custody or
            go.get('token_sha256')!=token_sha or go.get('worker_peer')!=peer['peer']):
        raise ValueError('nested lease is not bound to the exact enclosing worker GO')
    return record


def worker_remote_ready(state,code,generation,publication,token,source_digest,
                        run_custody_id,publisher,group):
    peer=authenticated_worker_peer()
    path=records.member(state,f'task-publications/{generation}/{publication}.json')
    record=records.load(path,65536)
    if not isinstance(record,dict):raise ValueError('reserved worker publication is missing')
    row=records.current(state,code,generation)
    session=record.get('worker_session') if isinstance(record,dict) else None
    if (row is None or record.get('task_code')!=code or record.get('generation')!=generation or
            record.get('id')!=publication or record.get('phase') not in ('starting','registered') or
            record.get('host')!='sknana' or not isinstance(session,dict) or
            session.get('peer')!=peer['peer'] or session.get('local')!=peer['local'] or
            not secrets.compare_digest(session.get('token_sha256',''),
                hashlib.sha256(str(token).encode()).hexdigest()) or
            source_digest!=record.get('source_profile_sha256') or
            source_digest!=row['source_profile_ref']['digest'] or
            not re.fullmatch('[0-9a-f]{64}',str(run_custody_id)) or
            not isinstance(publisher,dict) or set(publisher)!={'pid','boot','created'} or
            type(publisher.get('pid')) is not int or publisher['pid']<=0 or
            not isinstance(publisher.get('boot'),str) or
            type(publisher.get('created')) not in (int,float) or
            not math.isfinite(publisher['created']) or publisher['created']<=0 or
            type(group) is not int or group!=publisher['pid']):
        raise ValueError('worker source/run custody does not match the reserved Task session')
    if (record.get('phase')=='registered' and
            (record.get('identity')!=publisher or record.get('group')!=group or
             record.get('run_custody_id')!=run_custody_id)):
        raise ValueError('worker publication registration differs from its original READY')
    from .source_profiles import require
    require(state,row)
    if record.get('claim') is not None:
        from repair_lifecycle.records import lease_identity
        lease_identity(state,record['pr'],record['claim'])
    effect=record['worker_effect']
    holder=effect.get('holder')
    if not isinstance(holder,dict):raise ValueError('worker Task actor holder is missing')
    claimed=holder.get('claim')
    actor=(claimed.get('identity') if isinstance(claimed,dict) else holder.get('identity'))
    if not isinstance(actor,dict):raise ValueError('worker Task actor identity is missing')
    actoridentity={key:actor.get(key) for key in ('pid','boot','created')}
    if (type(actoridentity['pid']) is not int or actoridentity['pid']<=0 or
            not isinstance(actoridentity['boot'],str) or not actoridentity['boot'] or
            type(actoridentity['created']) not in (int,float) or
            not math.isfinite(actoridentity['created']) or actoridentity['created']<=0):
        raise ValueError('worker Task actor identity is invalid')
    go=dict(schema='task-effect-go/v1',scope='authenticated-worker-session/v1',
        publication_id=publication,run_custody_id=run_custody_id,task_code=code,
        generation=generation,packet_sha256=records.packet(row),pr=record['pr'],kind=record['kind'],
        source_profile_sha256=source_digest,publisheridentity=publisher,group=group,
        actoridentity=actoridentity,holder=holder,mode=effect['mode'],paths=effect['paths'],
        token_sha256=session['token_sha256'],worker_peer=session['peer'])
    go_path=records.member(state,'.task-close/task-effect-go/'+publication+'.json')
    previous=records.load(go_path)
    if previous is not None and previous!=go:
        raise ValueError('worker Task GO conflicts with the reserved session')
    if record.get('phase')=='registered':
        if not isinstance(previous,dict):
            raise ValueError('worker Task GO replay differs from the original session')
        return previous
    record=dict(record,identity=publisher,group=group,run_custody_id=run_custody_id,phase='registered')
    if previous is None:records.save(go_path,go)
    records.save(path,record)
    return go


def worker_remote_finish(state,code,generation,publication,token,run_custody_id,exit_code,group_stopped):
    peer=authenticated_worker_peer()
    path=records.member(state,f'task-publications/{generation}/{publication}.json')
    record=records.load(path,65536);go=records.load(records.member(
        state,'.task-close/task-effect-go/'+publication+'.json'))
    session=record.get('worker_session') if isinstance(record,dict) else None
    token_sha=hashlib.sha256(str(token).encode()).hexdigest()
    if (not isinstance(record,dict) or record.get('task_code')!=code or record.get('generation')!=generation or
            record.get('id')!=publication or
            not isinstance(session,dict) or session.get('peer')!=peer['peer'] or
            session.get('local')!=peer['local'] or
            not secrets.compare_digest(session.get('token_sha256',''),token_sha) or
            not isinstance(go,dict) or go.get('scope')!='authenticated-worker-session/v1' or
            go.get('run_custody_id')!=run_custody_id or go.get('token_sha256')!=token_sha or
            record.get('identity')!=go.get('publisheridentity') or record.get('group')!=go.get('group') or
            type(exit_code) is not int or not 0<=exit_code<=255 or group_stopped is not True):
        raise ValueError('worker Task completion does not match its authenticated GO session')
    if record.get('phase')=='completed':
        prior=record.get('worker_completion')
        if (not isinstance(prior,dict) or prior.get('run_custody_id')!=run_custody_id or
                prior.get('exit_code')!=exit_code or
                record.get('code')!=exit_code or
                records.load(records.member(state,'.task-close/worker-completions/'+publication+'.json'))!=prior or
                prior.get('sha256')!=digest({k:v for k,v in prior.items() if k!='sha256'})):
            raise ValueError('conflicting worker Task completion replay')
        return prior
    if record.get('phase')!='registered':raise ValueError('worker Task GO has not been completed')
    receipt=dict(schema='worker-task-completion/v1',scope='authenticated-worker-session/v1',
        publication_id=publication,task_code=code,generation=generation,
        packet_sha256=go['packet_sha256'],run_custody_id=run_custody_id,
        source_profile_sha256=go['source_profile_sha256'],worker_peer=peer['peer'],
        exit_code=exit_code,status='completed')
    receipt['sha256']=digest(receipt)
    receipt_path=records.member(state,'.task-close/worker-completions/'+publication+'.json')
    previous=records.load(receipt_path)
    if previous is not None and previous!=receipt:
        raise ValueError('worker Task completion conflicts with an earlier receipt')
    if previous is None:records.save(receipt_path,receipt)
    records.save(path,dict(record,phase='completed',code=exit_code,worker_completion=receipt))
    return receipt


def worker_remote_abort(state,code,generation,publication,token,reason):
    peer=authenticated_worker_peer()
    path=records.member(state,f'task-publications/{generation}/{publication}.json')
    record=records.load(path,65536)
    if not isinstance(record,dict) or not isinstance(reason,str) or not reason or len(reason)>256:
        raise ValueError('bounded pre-GO worker refusal required')
    session=record.get('worker_session')
    if (record.get('task_code')!=code or record.get('generation')!=generation or
            record.get('id')!=publication or
            not isinstance(session,dict) or session.get('peer')!=peer['peer'] or
            session.get('local')!=peer['local'] or
            not secrets.compare_digest(session.get('token_sha256',''),
                hashlib.sha256(str(token).encode()).hexdigest())):
        raise ValueError('worker refusal arrived after GO or from another session')
    if record.get('phase')=='completed' and isinstance(record.get('worker_refusal'),dict):
        refusal=record['worker_refusal']
        if refusal.get('reason')!=reason or records.load(records.member(
                state,'.task-close/worker-refusals/'+publication+'.json'))!=refusal or refusal.get('sha256')!=digest(
                    {k:v for k,v in refusal.items() if k!='sha256'}):
            raise ValueError('conflicting worker refusal replay')
        return refusal
    if (record.get('phase')!='starting' or
            records.load(records.member(state,'.task-close/task-effect-go/'+publication+'.json')) is not None):
        raise ValueError('worker refusal arrived after GO')
    refusal=dict(schema='worker-task-refusal/v1',publication_id=publication,
        task_code=code,generation=generation,source_profile_sha256=record['source_profile_sha256'],
        worker_peer=peer['peer'],reason=reason)
    refusal['sha256']=digest(refusal)
    refusal_path=records.member(state,'.task-close/worker-refusals/'+publication+'.json')
    previous=records.load(refusal_path)
    if previous is not None and previous!=refusal:
        raise ValueError('worker refusal conflicts with an earlier receipt')
    if previous is None:records.save(refusal_path,refusal)
    records.save(path,dict(record,phase='completed',code=75,worker_refusal=refusal))
    return refusal


def identity(pid):
    return dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                created=psutil.Process(pid).create_time(),observed=time.time())


def for_pr(state,pr):
    if type(pr) is not int or pr<=0:raise ValueError('bound Task lookup needs exact positive PR')
    from .capability import _find
    return _find(state,pr)  # Exact creation receipt also covers pre-bind restart.


def pr_open(state,pr):
    row=for_pr(state,int(pr))
    if row is not None:records.current(state,row['task_code'],row['generation'])


def authorize(state,context,pr=None,claim=None,*,observe_actor=True):
    bound_claim=None
    if pr is not None:
        if claim is None:raise ValueError('bound publication requires exact PR claim')
        from repair_lifecycle.records import lease_identity
        bound_claim=lease_identity(state,pr,claim)
    row=records.current(state,context['task_code'],context['generation']) if context else for_pr(state,pr)
    if row is None:raise ValueError('unassociated Task publisher requires explicit reconciliation; absence is not permission')
    records.current(state,row['task_code'],row['generation'])
    if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task lacks publication capability')
    from .source_profiles import require,require_actor
    require(state,row)
    if observe_actor:require_actor(state,row,bound_claim)
    from .local_projections import recover_working
    recovered=recover_working(state,row)
    if recovered['status']=='held':raise ValueError(recovered['reason'])
    row=recovered['row']
    from .local_projection_receipts import packet as packet_projection,capture as capture_projection
    retained=packet_projection(row)
    if capture_projection(state,retained['path'])!=retained:
        raise ValueError('canonical Task packet projection changed before GO')
    from .custody import validate_reservations
    validate_reservations(row)
    if pr is not None:
        if row.get('pr') not in (None,pr):raise ValueError('task and PR publication differ')
        if claim is not None:
            from pr_lifecycle import apply_locked
            apply_locked(state,pr,'check',lease=claim)
            from .capability import enforce_no_legacy
            enforce_no_legacy(state,row,pr)
    else:
        if context!=records.context(row):raise ValueError('initial publisher task holder changed')
        from repair_lifecycle.creation_recovery import require_holder
        require_holder(state,row['task_code'],context)
        if row['host']=='khalidWorks':
            pid=row['identity']['pid']
            if pid not in {os.getpid(),*(p.pid for p in psutil.Process().parents())}:
                raise ValueError('initial publisher is not the actual task holder')
            if identity(pid)['created']!=row['identity']['created'] or identity(pid)['boot']!=row['identity']['boot']:
                raise ValueError('initial publisher process identity changed')
    return row


def enclosing_go(state,context,pr,claim):
    """Bind a trusted nested lease publisher to its enclosing Task GO.

    lease-publish.py is itself the already-authorized Task child. Its writer
    subprocess is covered by that child's original process/run census, so it
    must not create a second Task publication lacking an independent GO.
    This lookup succeeds only when the current process is the exact registered
    publisher and its code-owned local GO/run/source records still agree.
    """
    row=authorize(state,context,pr,claim,observe_actor=False)
    if row is None:return None
    directory=records.member(state,'task-publications/'+row['generation'])
    if directory.is_symlink():raise ValueError('unsafe Task publisher custody')
    current=identity(os.getpid());matches=[]
    for path in sorted(directory.glob('*.json')):
        value=records.load(path,65536)
        if (value.get('schema')=='task-publication/v1' and
                value.get('generation')==row['generation'] and
                value.get('task_code')==row['task_code'] and
                value.get('packet_sha256')==records.packet(row) and
                value.get('identity',{}).get('pid')==os.getpid()):
            matches.append((path,value))
    if not matches:return None
    if len(matches)!=1:raise ValueError('ambiguous enclosing Task publisher identity')
    path,value=matches[0]
    binding=value.get('producer_binding');capture=value.get('run_custody')
    if (value.get('phase')!='registered' or value.get('host')!='khalidWorks' or
            value.get('identity',{}).get('boot')!=current['boot'] or
            value.get('identity',{}).get('created')!=current['created'] or
            value.get('group')!=os.getpgrp() or value.get('pr')!=pr or
            value.get('claim')!=claim or not isinstance(binding,dict) or
            value.get('producer_binding_sha256')!=digest(binding) or
            value.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
            binding.get('source_profile_digest')!=row['source_profile_ref']['digest']):
        raise ValueError('enclosing Task publisher identity or claim differs')
    from . import run_custody,producer_binding
    run_custody.registered(state,capture)
    actor={key:binding.get('actor',{}).get(key) for key in ('pid','boot','created')}
    go=records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json'))
    if (not isinstance(go,dict) or go.get('schema')!='task-effect-go/v1' or
            go.get('scope')!='local-only' or go.get('publication_id')!=value['id'] or
            go.get('run_custody_id')!=capture.get('id') or go.get('kind')!=value.get('kind') or
            go.get('task_code')!=row['task_code'] or go.get('generation')!=row['generation'] or
            go.get('packet_sha256')!=records.packet(row) or go.get('pr')!=pr or
            go.get('publisheridentity')!=capture.get('publisheridentity') or
            go.get('actoridentity')!=actor or go.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
            capture.get('publisheridentity',{}).get('pid')!=os.getpid() or
            capture.get('group')!=os.getpgrp()):
        raise ValueError('enclosing Task GO/run/source evidence differs')
    if producer_binding.observe_idle(binding)!=actor:
        raise ValueError('enclosing Task source controller identity changed')
    return value


def enclosing_creation_claim(state,row,pr):
    """Prove bootstrap claim issue/release belongs to its successful create GO."""
    from . import run_custody
    from repair_lifecycle.creation_records import request as creation_request
    from repair_lifecycle.creation_ready import receipt
    from repair_lifecycle.creation_transport import verify
    directory=records.member(state,'task-publications/'+row['generation'])
    if directory.is_symlink():raise ValueError('unsafe Task publisher custody')
    candidate=[]
    for path in sorted(directory.glob('*.json')):
        value=records.load(path,65536)
        if (not isinstance(value,dict) or value.get('task_code')!=row['task_code'] or
                value.get('generation')!=row['generation'] or value.get('packet_sha256')!=records.packet(row)):
            raise ValueError('Task publisher identity is uncertain')
        if value.get('phase')!='completed':
            if (value.get('kind')!='create' or value.get('host')!='khalidWorks' or
                    value.get('pr') is not None or value.get('phase')!='registered'):
                return None
            candidate.append(value)
    if len(candidate)!=1:return None
    effect=candidate[0];publisher_record=effect.get('identity');binding=effect.get('producer_binding')
    custody=effect.get('run_custody')
    if (not isinstance(publisher_record,dict) or not isinstance(binding,dict) or not isinstance(custody,dict) or
            publisher_record.get('pid')!=effect.get('group') or
            effect.get('source_profile_sha256')!=row.get('source_profile_ref',{}).get('digest') or
            effect.get('producer_binding_sha256')!=digest(binding) or
            binding.get('source_profile_digest')!=row.get('source_profile_ref',{}).get('digest')):
        return None
    try:publisher=run_custody.identity(publisher_record)
    except (KeyError,TypeError,ValueError):return None
    current=identity(publisher['pid'])
    if any(current.get(key)!=publisher.get(key) for key in ('pid','boot','created')):
        return None
    if os.getpgid(os.getpid())!=effect['group'] or os.getpgid(publisher['pid'])!=effect['group']:
        return None
    try:
        ancestor=any(parent.pid==publisher['pid'] and parent.create_time()==publisher['created']
                     for parent in psutil.Process(os.getpid()).parents())
    except psutil.Error:return None
    if not ancestor:return None
    registered=run_custody.registered(state,custody)
    go=records.load(records.member(state,'.task-close/task-effect-go/'+effect['id']+'.json'))
    actor={key:binding.get('actor',{}).get(key) for key in ('pid','boot','created')}
    if (registered.get('task_code')!=row['task_code'] or registered.get('generation')!=row['generation'] or
            registered.get('packet_sha256')!=records.packet(row) or registered.get('publisheridentity')!=publisher or
            registered.get('group')!=effect['group'] or not isinstance(go,dict) or
            go.get('schema')!='task-effect-go/v1' or go.get('scope')!='local-only' or
            go.get('publication_id')!=effect['id'] or go.get('run_custody_id')!=custody.get('id') or
            go.get('kind')!='create' or go.get('task_code')!=row['task_code'] or
            go.get('generation')!=row['generation'] or go.get('packet_sha256')!=records.packet(row) or
            go.get('publisheridentity')!=publisher or go.get('actoridentity')!=actor or
            go.get('source_profile_sha256')!=effect['source_profile_sha256']):
        return None
    from .capability import _claim
    claim=_claim(state,pr)
    if claim is None:return None
    if (not isinstance(claim,dict) or set(claim)!={'host','generation','identity'} or
            claim.get('host') not in ('khalidWorks','sknana') or
            not isinstance(claim.get('identity'),dict) or
            set(claim['identity'])!={'pid','boot','created'}):return None
    # _claim already verifies the central lease and returns its normalized
    # identity. Re-validating it as a raw {host,pid,generation} lease rejects
    # genuine claims because those fields intentionally no longer exist here.
    bound=claim
    intent=records.load(records.member(state,
        'pr-creations/'+row['task_code']+'-'+row['generation']+'.json'))
    if (not isinstance(intent,dict) or intent.get('phase') not in ('verified','completed') or
            intent.get('creation_receipt')!=receipt(intent) or verify(intent)!=pr):return None
    request=creation_request(intent.get('request'))
    task_actor={key:row.get('identity',{}).get(key) for key in ('pid','boot','created')}
    request_actor={key:request.get(key) for key in ('pid','boot','created')}
    if (request.get('task_code')!=row['task_code'] or request.get('task_generation')!=row['generation'] or
            request.get('packet_sha256')!=records.packet(row) or request.get('host')!=row.get('host') or
            request_actor!=task_actor or bound.get('host')!=request.get('host') or
            bound.get('identity')!=request_actor or actor!=request_actor):return None
    return dict(publication_id=effect['id'],claim=bound,creation_receipt=intent.get('creation_receipt'))


def register(state,context,kind,publisher,host,*,pr=None,claim=None,group=None):
    if kind not in {'publish','create','admission','bind-locks','writer','projection'}:raise ValueError('typed task effect required')
    row=authorize(state,context,pr,claim)
    if row is None:return None
    if os.environ.get('BALOOT2_SHADOW','1')!='0':raise ValueError('shadow task publication refuses writes')
    if host not in ('khalidWorks','sknana') or type(publisher.get('pid')) is not int or publisher['pid']<=0:
        raise ValueError('actual publisher identity required')
    key=uuid.uuid4().hex
    record=dict(schema='task-publication/v1',id=key,task_code=row['task_code'],generation=row['generation'],
                packet_sha256=records.packet(row),kind=kind,pr=pr,host=host,identity=publisher,
                group=group,phase='registered',claim=claim,coordinator=identity(os.getpid()),
                source_profile_sha256=row['source_profile_ref']['digest'])
    path=records.member(state,f'task-publications/{row["generation"]}/{key}.json');records.save(path,record)
    return record


def finish(state,record,code,*,certain):
    if record is None:return
    path=records.member(state,f'task-publications/{record["generation"]}/{record["id"]}.json')
    current=records.load(path)
    if current!=record:raise ValueError('task publication custody changed')
    records.save(path,dict(record,phase='completed' if certain else 'uncertain',code=code))


def group_stopped(group):
    if type(group) is not int or group<=0:return False
    try:
        for process in psutil.process_iter(['pid','status']):
            if process.info['status'] in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD):continue
            try:
                if os.getpgid(process.pid)==group:return False
            except ProcessLookupError:continue
        return True
    except (OSError,psutil.Error):return False


def stopped(state,host,saved,group=None):
    from claim_identity import dead
    if not dead(state,host,saved):return False
    # An absent remote coordinator never establishes descendant absence.
    return host=='khalidWorks' and group is not None and group_stopped(group)


def drain(state,row,pr):
    """Caller holds claim mutex; closing is saved before another GO can enter."""
    if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task publisher reconciliation required')
    from .source_profiles import require
    require(state,row)
    from .local_projections import recover_working
    recovered=recover_working(state,row)
    if recovered['status']=='held':raise ValueError(recovered['reason'])
    if recovered['row']!=row:raise ValueError('working metadata recovered; reobserve terminal identity')
    inventory={};receipts=[];publications=[]
    directory=records.member(state,'task-publications/'+row['generation'])
    if directory.is_symlink():raise ValueError('unsafe Task publisher custody')
    for path in sorted(directory.glob('*.json')):
        value=records.load(path,65536)
        if (value.get('schema')!='task-publication/v1' or value.get('generation')!=row['generation'] or
                value.get('task_code')!=row['task_code'] or value.get('packet_sha256')!=records.packet(row)):
            raise ValueError('Task publisher identity is uncertain')
        inventory[path.name]=digest(value)
        # A completion receipt is code-owned, and all later effects must still
        # register through this task's monotonic barrier.
        if value.get('host')=='sknana':
            if value.get('phase')!='completed':
                raise ValueError('authenticated worker Task session is unresolved')
        elif value.get('phase')!='completed' and not stopped(state,value['host'],value['identity'],value.get('group')):
            raise ValueError('task publisher is live or unknown')
        receipts.append(dict(id=value['id'],sha256=digest(value),phase=value['phase']))
        publications.append(value)
    from .publication_drain import local as run_drain
    census=run_drain(state,row,publications)
    inventory['run_reference_census']=digest(census)
    receipts.append(dict(kind='actual-run-reference-drain',evidence=census))
    from .capability import enforce_no_legacy
    claim_inspection=enforce_no_legacy(state,row,pr)
    inventory['claim_inspection']=digest(claim_inspection)
    receipts.extend(claim_inspection['receipts'])
    previous=records.load(records.member(state,f'publication-{pr}.json'),65536)
    if previous is not None and not stopped(state,previous['host'],previous['identity']):
        raise ValueError('PR publisher is live or unknown')
    intent=records.load(records.member(state,f'pr-creations/{row["task_code"]}-{row["generation"]}.json'))
    if intent is not None:
        from repair_lifecycle.creation_transport import created
        if created(intent)!=pr:raise ValueError('creation outcome/PR remains uncertain')
    return dict(schema='task-publisher-drain/v1',task_code=row['task_code'],generation=row['generation'],
                packet_sha256=records.packet(row),registry_sha256=digest(inventory),receipts=receipts)


def stop(child):
    if child is None:return
    try:os.killpg(child.pid,signal.SIGKILL)
    except ProcessLookupError:pass
    try:child.wait(timeout=2)
    except (psutil.Error,subprocess.TimeoutExpired):pass


def drain_unbound(state,row):
    if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task publisher reconciliation required')
    from .source_profiles import require
    require(state,row)
    publications=[]
    for path in sorted(records.member(state,'task-publications/'+row['generation']).glob('*.json')):
        value=records.load(path,65536)
        if (value.get('schema')!='task-publication/v1' or value.get('generation')!=row['generation'] or
                value.get('task_code')!=row['task_code'] or value.get('packet_sha256')!=records.packet(row)):
            raise ValueError('Task publisher identity is uncertain')
        if value.get('host')=='sknana':
            if value.get('phase')!='completed':
                raise ValueError('authenticated worker recovery session is unresolved')
        elif value.get('phase')!='completed' and not stopped(state,value['host'],value['identity'],value.get('group')):
            raise ValueError('Task recovery publisher is live or unknown')
        publications.append(value)
    from .publication_drain import local as run_drain
    run_drain(state,row,publications)
    return True
