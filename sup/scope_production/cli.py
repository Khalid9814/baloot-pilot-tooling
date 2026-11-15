"""CLI adapter for one bounded, source-bound measurement transaction."""
import json
import subprocess
from pathlib import Path
from .contract import sha, encoded
from .producer import produce
from .storage import atomic, regular_directory
from .adapters import Models


def measure(a, source_plan):
    from .admission import lease,capacity
    root=Path(__file__).resolve().parents[2]
    from .phases import Deferred
    try:
        with lease(a.state,a.measure_slice,a.reservation_fd) as descriptor:
            capacity(root,a.state,a.measure_slice)
            return measured(a,source_plan,descriptor,root)
    except Deferred as error:
        from .waiting import publish
        publish(a,error)
        print(json.dumps(dict(status='backoff',slice_id=a.measure_slice,reason=str(error))))
        return 75


def measured(a,source_plan,descriptor,root):
    from .configuration import values
    from .context import provider as source_provider
    from agreement_producer_parts.task_context import measurement_source
    configured=values(a)
    provider=source_provider(source_plan,a)
    current=provider.git('rev-parse','origin/main^{commit}')
    import re
    if current.returncode or not re.fullmatch('[0-9a-f]{40}',current.stdout.strip()):
        raise ValueError('trusted current repository base unavailable')
    base=a.base or current.stdout.strip()
    if base!=current.stdout.strip():raise ValueError('scope measurement must use the trusted current origin/main base')
    slice_,plan,_,_=measurement_source(provider,a.measure_slice,base)
    if slice_.get('kind')!='PR' or slice_.get('status') not in ('TODO','QUEUED'):
        raise ValueError('scope measurement slice is not executable')
    identity = dict(slice_id=slice_['slice_id'], source_sha256=source_plan['_source_sha256'], base=base,
                    input_sha256=sha(encoded(slice_)))
    target = regular_directory(Path(a.state)/'plan-scope-actions')/(slice_['slice_id']+'.json')
    try:
        outcome = produce(plan, slice_, provider, base, Models(state=a.state, provider=provider, reservation_fd=descriptor, admission_root=root, allow_new=not a.reconcile_only, **configured))
        current=provider.git('rev-parse','origin/main^{commit}')
        if current.returncode or current.stdout.strip()!=base:
            raise ValueError('trusted current base changed during scope measurement')
        atomic(target, encoded(dict(identity, **outcome)))
        print(json.dumps(outcome, ensure_ascii=False))
        if outcome['status']=='pending-partition':
            from .phases import Deferred
            from .waiting import publish
            publish(a,Deferred(outcome['reason'],cause='partition-reconciliation'),pending=outcome['pending'])
            return 76  # Supervised reconciliation, never installation or phase retry.
        return 0
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        from .phases import Deferred, Exhausted, UnknownOutcome, SemanticRefusal
        from .adapters import NotStarted
        status=('backoff' if isinstance(error,Deferred) else 'budget-exhausted' if isinstance(error,Exhausted)
                else 'not-started' if isinstance(error,NotStarted) else 'unknown' if isinstance(error,UnknownOutcome)
                else 'semantic-refusal' if type(error) is SemanticRefusal else 'local-refusal')
        outcome=dict(identity,status=status,reason=str(error),action='Retain exact artifacts; reconcile bounded infrastructure attempts. Semantic FAIL is not retried for PASS.')
        if status=='semantic-refusal':
            from .refusal import publish
            publish(a,error)
        if status=='backoff':
            from .waiting import publish
            publish(a,error)
        atomic(target,encoded(outcome));print(json.dumps(outcome,ensure_ascii=False))
        return 75 if status=='backoff' else 2 if status=='semantic-refusal' else 1


def reconcile(a,source_plan):
    """Activate only explicit supervisor replacements for an exact pending proof.

    The input selects retained references, never an effective row or permission.
    The partition verifier reconstructs current source/Owner and each old/new
    receipt under its writer lock before replacing the single active wrapper.
    """
    from .storage import read_regular
    from .contract import MAX_TOTAL_BYTES,record_artifact
    from .context import provider as source_provider
    from .authority import current_base
    from .admission import lease,capacity
    from .partitions import reconcile as activate
    from agreement_producer_parts.task_context import measurement_source
    value=json.loads(read_regular(a.reconcile_partitions,MAX_TOTAL_BYTES))
    if (not isinstance(value,dict) or set(value)!={'pending','supervisor_receipts'} or
            not isinstance(value['supervisor_receipts'],list)):
        raise ValueError('partition reconciliation requires pending and supervisor receipt references')
    provider=source_provider(source_plan,a)
    pending=record_artifact(provider,value['pending'])
    record=record_artifact(provider,pending['record'])
    payload=record_artifact(provider,record['proposal']);base=payload['base'];sid=payload['slice_id']
    if a.base not in (None,base):raise ValueError('partition reconciliation requested base differs from full proof')
    current_base(provider,base)
    root=Path(__file__).resolve().parents[2]
    with lease(a.state,sid,a.reservation_fd):
        capacity(root,a.state,sid)
        row,plan,_,_=measurement_source(provider,sid,base)
        result=activate(plan,row,provider,value['pending'],value['supervisor_receipts'])
        current_base(provider,base)
        target=regular_directory(Path(a.state)/'plan-scope-actions')/(sid+'.json')
        atomic(target,encoded(dict(result,reconciliation=value['pending'])))
    print(json.dumps(result,ensure_ascii=False))
    return 0
