"""Live authority for bounded rollout; no declaration or probe alone is a grant."""
from dataclasses import dataclass
from pathlib import Path
import time
from health_parts import merge_rollout_store as store
from health_parts.merge_rollout_contract import encoded,digest,read_proposal,verify_owner_assent
from health_parts.merge_probe_context import observe_source,regular
from health_parts.merge_probe_task import entry_context,publish_task,read_descriptor


@dataclass(frozen=True)
class Current:
    context: object
    value: dict
    at: float


def observe(*,repo=None,pr=None):
    context=entry_context(pr=pr,product_repo=repo)
    value=observe_source(context)
    return Current(context,value,time.monotonic())


def owner(current):
    from plan_owner import Owner,CHAIN
    context=current.context;tasks=Path(context.tasks)
    return Owner({},lambda:regular(tasks/'claude-ledger.md').decode(),
                 lambda:regular(tasks/'owner-answers.chain.tsv').decode(),state=context.state,
                 expected_head=lambda:CHAIN.checkpoint_head(context.owner_checkpoint,read=regular))


def verify(current,raw,receipt,purpose):
    value=read_proposal(raw)
    if Path(current.context.state).resolve()!=Path(current.context.state):
        raise ValueError('rollout current state route differs')
    assent=verify_owner_assent(raw,receipt,owner(current),purpose=purpose,
                              current_binding=current.value['binding'],now=time.time())
    return value,assent


def final_guard(current,raw,receipt,purpose):
    """No network under the local publication CAS; refuse a delayed observation.

The full source/PR observation precedes the lock. Local landing/current Owner
proof is re-read within it. External GitHub writes are not atomically locked by
this host mutex; the actual merge gate still verifies the exact candidate.
"""
    from health_parts.merge_probe_context import verified_landing
    if type(current) is not Current:raise ValueError('code-owned current observation required')
    age=time.monotonic()-current.at
    if not 0<=age<=2:
        raise ValueError('rollout final context aged while waiting')
    context=current.context
    generation=verified_landing(context.deployment,context.tooling_commit)
    if generation.name!=current.value['binding']['generation']:
        raise ValueError('rollout generation changed before publication')
    verify(current,raw,receipt,purpose)
    if owner(current).checkpoint()!=current.value['owner_checkpoint']:
        raise ValueError('Owner checkpoint changed before publication')
    if not 0<=time.monotonic()-current.at<=2:
        raise ValueError('rollout final verification exhausted freshness bound')


def record(raw,receipt,purpose,probe=None,revalidation=None):
    return dict(schema=1,purpose=purpose,proposal=raw.decode(),owner_receipt=receipt,
                probe=probe,revalidation=revalidation)


def install_stage(raw,receipt):
    current=observe();verify(current,raw,receipt,'staged')
    expected,_=store.current(current.context.state)
    latest=observe()
    if latest.value!=current.value:raise ValueError('staging context changed')
    value=record(raw,receipt,'staged')
    return store.commit(latest.context.state,expected,value,
                        lambda:final_guard(latest,raw,receipt,'staged'))


def activate(raw,receipt,nonce):
    from health_parts.merge_probe_receipt import read_observation,read_current_observation
    from health_parts.merge_probe_run import run
    current=observe();proposal,_=verify(current,raw,receipt,'activate')
    expected,previous=store.current(current.context.state)
    with publish_task() as task:
        approved=read_observation(task,nonce,activation=(raw,receipt))
        if approved['receipt_sha256']!=proposal['probe_sha256']:
            raise ValueError('activation names another executable receipt')
        # Known replay revalidates the original complete input inventory rather
        # than launching a second probe or rewriting the installed record.
        if (previous and previous.get('purpose')=='activate' and previous.get('proposal')==raw.decode()
                and previous.get('owner_receipt')==receipt and previous.get('probe')==dict(nonce=nonce,sha256=approved['receipt_sha256'])):
            checked=read_current_observation(task,previous['revalidation']['nonce'])
            if checked['receipt_sha256']!=previous['revalidation']['sha256']:
                raise ValueError('retained activation revalidation changed')
            latest=observe()
            if latest.value!=current.value:raise ValueError('activation replay context changed')
            return store.commit(latest.context.state,expected,previous,
                                lambda:final_guard(latest,raw,receipt,'activate'))
        # Owner's new approval must not create a cache-equality dead end or
        # waive current Completion. Execute the same GET-only full verifier now.
        run(task)
        _,descriptor=read_descriptor(task.descriptor)
        checked=read_current_observation(task,descriptor['nonce'])
        latest=observe()
        if latest.value!=current.value:raise ValueError('activation source/authority changed')
        value=record(raw,receipt,'activate',
                     dict(nonce=nonce,sha256=approved['receipt_sha256']),
                     dict(nonce=descriptor['nonce'],sha256=checked['receipt_sha256']))
        return store.commit(latest.context.state,expected,value,
                            lambda:final_guard(latest,raw,receipt,'activate'))


def current_policy(state,*,repo=None,pr=None):
    """Health and gate share this reader; only exact staged context can exempt."""
    _,value=store.current(state)
    if value is None:raise ValueError('explicit current rollout declaration is missing')
    keys={'schema','purpose','proposal','owner_receipt','probe','revalidation'}
    if (not isinstance(value,dict) or set(value)!=keys or value['schema']!=1 or
            value['purpose'] not in ('staged','activate') or not isinstance(value['proposal'],str)):
        raise ValueError('rollout record schema differs')
    current=observe(repo=repo,pr=pr)
    if not Path(state).samefile(current.context.state):raise ValueError('rollout state context differs')
    raw=value['proposal'].encode();proposal,assent=verify(current,raw,value['owner_receipt'],value['purpose'])
    if value['purpose']=='staged':
        if value['probe'] is not None or value['revalidation'] is not None:
            raise ValueError('staging cannot claim a successful executable probe')
    else:
        # Activation cannot silently lose its exact protected successful receipt.
        for key in ('probe','revalidation'):
            ref=value[key]
            if not isinstance(ref,dict) or set(ref)!={'nonce','sha256'}:
                raise ValueError('activation receipt identity missing')
            from health_parts.merge_rollout_contract import hex_value
            if not all(hex_value(ref[k],64) for k in ref):raise ValueError('activation receipt identity invalid')
            directory=Path(state)/'.merge-probe-runs'/ref['nonce']
            data=regular(directory/'receipt.json')
            if digest(data)!=ref['sha256']:raise ValueError('activation receipt changed')
            import json
            historical=json.loads(data)
            if (encoded(historical)!=data or historical.get('status')!='completed' or
                    historical.get('purpose')!='merge-readonly-observation' or
                    historical.get('before')!=historical.get('after') or
                    historical.get('before',{}).get('binding')!=current.value['binding']):
                raise ValueError('activation executable observation identity differs')
            artifacts=historical.get('artifacts')
            required={'execution.json','transport.jsonl','stdout.txt.sha256','stderr.txt.sha256'}
            if not isinstance(artifacts,dict) or set(artifacts)!=required:
                raise ValueError('activation executable artifact index missing')
            for name,expected in artifacts.items():
                if not hex_value(expected,64) or digest(regular(directory/name))!=expected:
                    raise ValueError('activation executable artifact changed')
            from health_parts.merge_probe_receipt import validate_execution
            validate_execution(directory,current.value['binding'])
        if value['probe']['sha256']!=proposal['probe_sha256']:
            raise ValueError('activation probe binding differs')
    return dict(purpose=value['purpose'],proposal_sha256=digest(raw),expires_at=assent.expires_at,
                binding=current.value['binding'])
