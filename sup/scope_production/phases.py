"""Durable bounded phase attempts; unknown results reconcile before explicit retry."""
import json
import re
import time
from .contract import encoded,sha
from .adapters import NotStarted,AdmissionWait


class Deferred(ValueError):
    def __init__(self,message,*,cause='phase-backoff',next_due=None):
        super().__init__(message);self.cause=cause;self.next_due=next_due
class Exhausted(ValueError):pass
class UnknownOutcome(ValueError):pass
class SemanticRefusal(ValueError):
    """Only producer verdict classification raises this with a retained full-proof review."""
    def __init__(self,message,review):
        super().__init__(message);self.review=review


def phase(directory,name,agent,subject,effects,lock_fd,*,clock=None):
    # Caller holds the same lock inherited by the owned boundary guardian.
    # Reacquiring it proves the previous owned process tree has finished reaping.
    from .storage import atomic
    clock=clock or time.time
    from plan_remedy import retry_number
    path=directory/(name+'-attempts.json')
    binding=dict(stage=name,agent=agent,request_sha256=sha(encoded(subject)),model=effects.models[agent])
    if path.is_symlink():raise ValueError('symlinked scope phase ledger')
    ledger=json.loads(path.read_bytes()) if path.exists() else dict(version=1,binding=binding,attempts=[])
    if ledger.get('version')!=1 or ledger.get('binding')!=binding:raise ValueError('scope phase input/model changed')
    attempts=ledger.get('attempts')
    if not isinstance(attempts,list):raise ValueError('scope attempt ledger malformed')
    generations={}
    for row in attempts:
        group=generations.setdefault(row.get('generation'),[]);group.append(row.get('attempt'))
        if not row.get('generation') or len(group)>3 or group!=list(range(1,len(group)+1)):
            raise ValueError('scope attempts exceed or differ from per-generation budget')
    def save():atomic(path,encoded(ledger))
    def confirm(row,result):
        # Even a cached or injected response is re-consumed via the proof contract.
        checked=effects.consume(result['proof'],encoded(row['envelope']))
        row.update(status='confirmed',proof=checked['proof'],finished=clock())
        if result.get('diagnostic_archive'):row['diagnostic_archive']=result['diagnostic_archive']
        save()
        return checked
    if attempts:
        prior=attempts[-1];raw=encoded(prior['envelope'])
        if prior['envelope'].get('request')!=subject or prior['envelope'].get('agent')!=agent or prior['envelope'].get('stage')!=name or prior['envelope'].get('model')!=effects.models[agent]:
            raise ValueError('saved scope envelope subject differs')
        if prior['status']=='confirmed':return effects.consume(prior['proof'],raw)
        # Check completion before consulting any retry clock or budget.
        recovered=effects.recover(raw)
        if recovered is not None:return confirm(prior,recovered)
        if prior['status'] not in ('not-started','unknown','reserved'):raise ValueError('scope attempt status invalid')
        if prior['status']=='reserved':
            prior.update(status='unknown',finished=clock(),reason='interrupted invocation; no complete exact proof recovered');save()
        generation_prior=next((row for row in reversed(attempts) if row['generation']==effects.generation),None)
        mapped=(dict(generation_prior,status='failed' if generation_prior['status']=='not-started' else 'running')
                if generation_prior is not None else {})
        number=retry_number(mapped,clock())
        if number is None:
            if generation_prior['attempt']>=3:raise Exhausted('scope infrastructure budget exhausted after reconciliation')
            raise Deferred('scope retry backoff pending after '+generation_prior['status'],
                           next_due=generation_prior.get('finished',generation_prior['started'])+60*generation_prior['attempt'])
    else:number=1
    if not effects.allow_new:raise Deferred('reconciliation has no complete proof; no new model invocation permitted')
    raw=effects.prepare(agent,name,subject)
    row=dict(attempt=number,generation=effects.generation,status='reserved',started=clock(),envelope=json.loads(raw));attempts.append(row);save()
    try:
        effects.prerequisites()  # explicit no-launch classification only here
    except NotStarted as error:
        row.update(status='not-started',finished=clock(),reason=str(error));save();raise
    try:
        return confirm(row,effects.execute(raw,lock_fd))
    except BaseException as error:
        if type(error) is AdmissionWait:
            # Only undo the reservation created by THIS call, and retain its
            # no-invocation observation before saving the smaller attempt list.
            # A crash before that save remains conservatively reserved/unknown.
            if attempts[-1] is not row or row['status']!='reserved':raise
            from .storage import regular_directory,immutable
            observed=dict(version=1,kind='SCOPE_PHASE_ADMISSION_WAIT',binding=binding,
                envelope_sha256=sha(raw),attempt=number,generation=effects.generation,
                started=row['started'],finished=clock(),cause=error.cause,next_due=error.next_due)
            wait=regular_directory(directory/'admission-waits')/(sha(encoded(observed))+'.json')
            immutable(wait,encoded(observed))
            attempts.pop();ledger['last_admission_wait']=wait.name;save()
            raise Deferred(str(error),cause=error.cause,next_due=error.next_due) from error
        # Includes process interruption between successful model output and write.
        # A later tick can consume its complete receipt without a second call.
        row.update(status='unknown',finished=clock(),reason=type(error).__name__+': '+str(error));save()
        if isinstance(error,Exception):raise UnknownOutcome('scope outcome unknown; reconcile '+str(path)) from error
        raise


def confirmed_refusal(state,sid,transaction,reply,review):
    """A typed transport refusal must refer to the exact confirmed review phase."""
    from pathlib import Path
    from agreement_sources import read_regular
    envelope=reply['envelope'];stage=envelope['stage']
    if (not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*',sid) or not re.fullmatch('[0-9a-f]{64}',transaction) or
            stage not in ('review-codex','review-claude')):raise ValueError('invalid scope refusal ledger identity')
    relative='plan-scope-measurements/'+sid+'/'+transaction+'/'+stage+'-attempts.json'
    ledger=json.loads(read_regular(Path(state),relative))
    binding=dict(stage=stage,agent=envelope['agent'],request_sha256=sha(encoded(envelope['request'])),model=envelope['model'])
    attempts=ledger.get('attempts');last=attempts[-1] if isinstance(attempts,list) and attempts else {}
    if (ledger.get('version')!=1 or ledger.get('binding')!=binding or last.get('status')!='confirmed' or
            last.get('proof')!=review['proof'] or last.get('envelope')!=envelope):
        raise ValueError('scope semantic refusal lacks its exact confirmed phase ledger')
    generations={}
    for attempt in attempts:
        group=generations.setdefault(attempt.get('generation'),[]);group.append(attempt.get('attempt'))
        if not attempt.get('generation') or len(group)>3 or group!=list(range(1,len(group)+1)):
            raise ValueError('scope refusal phase budget differs')
