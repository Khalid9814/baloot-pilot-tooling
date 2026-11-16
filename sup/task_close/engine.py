"""Exact terminal proof joins publisher drain, owned retirement and accounting."""
import os
import subprocess
from pathlib import Path
from time import monotonic
from . import records,identity,publishers,projections,completion,notifications,claims
from repair_lifecycle.records import digest


def candidates(state,pr):
    matches=[]
    for path in sorted(records.member(state,'task-leases').glob('*.json')):
        row=records.load(path)
        if row.get('pr')==pr:matches.append(row);continue
        if row.get('pr') is None:
            intent=records.load(records.member(state,f'pr-creations/{row["task_code"]}-{row["generation"]}.json'))
            if intent is not None:
                try:
                    from repair_lifecycle.creation_transport import created
                    if created(intent)==pr:matches.append(row)
                except (OSError,ValueError,KeyError,TypeError):pass # Unknown stays unbound, never qualifies.
    if len(matches)!=1:raise ValueError('one exact canonical task/PR origin required')
    return matches[0]


def prepare(state,row,observed,observed_at):
    value=identity.identify(state,row,observed);key=digest(value)
    with records.locked(state):
        current=records.task(state,row['task_code'])
        if current!=row:raise ValueError('terminal task changed during provider observation')
        if not 0<=monotonic()-observed_at<=2:raise ValueError('terminal identity observation expired')
        if current.get('phase') not in records.ACTIVE:raise ValueError('terminal task generation already closing')
        drain=publishers.drain(state,current,value['pr'])
        initial=records.load(records.member(state,'initial-publications/'+row['task_code']+'.json'))
        if initial is not None and (initial.get('generation')!=row['generation'] or
                initial.get('task_code')!=row['task_code'] or initial.get('packet_sha256')!=records.packet(row) or
                initial.get('values',{}).get('W')!=row.get('run')):
            raise ValueError('initial publication preimage does not belong to exact terminal task')
        settlement=dict(before=initial,after=None if initial is None else
                        dict(initial,status='terminal-closed',terminal_event=key))
        claim_before=claims.capture(state,current,drain,value['pr'])
        event=dict(schema='task-terminal-event/v1',id=key,identity=value,task_before=current,
                   observation=dict(main=observed['main'],provider_sha256=observed['provider_sha256']),
                   projections=projections.plan(current,drain),initial_publication=settlement,drain=drain,claim_before=claim_before)
        if not 0<=monotonic()-observed_at<=2:raise ValueError('terminal identity observation expired during drain')
        barrier_path=records.member(state,'.task-close/by-task/'+row['task_code']+'-'+row['generation']+'.json')
        barrier=dict(schema='task-terminal-prepare/v1',event_id=key,event_sha256=digest(event),event=event)
        previous=records.load(barrier_path)
        if previous is not None and previous!=barrier:raise ValueError('terminal prepare intent has foreign bytes')
        # This ONE durable, self-contained record fences all future GO/update
        # before separate event/journal/lease publications. Every later write
        # can be reconstructed without another provider call or another GO.
        if previous is None:records.save(barrier_path,barrier)
        install_event(state,barrier)
        journal=dict(schema='task-terminal-close/v1',event_id=key,phase='closing',drain=drain)
        old=records.load(records.journal_path(state,key))
        if old is not None and old!=journal:raise ValueError('terminal close already has another replay phase')
        records.save(records.journal_path(state,key),journal)
        records.save(records.member(state,'task-leases/'+row['task_code']+'.json'),
                     dict(current,phase='closing',terminal_event=key,pr=value['pr']))
        return event


def install_event(state,barrier):
    event=barrier.get('event')
    if (barrier.get('schema')!='task-terminal-prepare/v1' or not isinstance(event,dict) or
            event.get('id')!=barrier.get('event_id') or digest(event)!=barrier.get('event_sha256') or
            event.get('schema')!='task-terminal-event/v1' or digest(event.get('identity'))!=event.get('id')):
        raise ValueError('terminal self-contained prepare intent differs')
    path=records.event_path(state,event['id']);old=records.load(path)
    if old is not None and old!=event:raise ValueError('terminal immutable event preimage differs')
    if old is None:records.save(path,event)
    return event


def prepared(state,row):
    with records.locked(state):
        current=records.task(state,row['task_code'])
        if current['generation']!=row['generation']:raise ValueError('terminal prepare lost Task generation')
        barrier=records.load(records.member(state,'.task-close/by-task/'+row['task_code']+'-'+row['generation']+'.json'))
        if barrier is None:return None
        event=install_event(state,barrier)
        if not records.belongs(current,event['identity']):raise ValueError('terminal prepare lost exact Task binding')
        return event


def result(event,status,count=None,completion_result=None,**fields):
    return dict(status=status,event_id=event['id'],terminal=event['identity']['terminal'],count=count,
                completion=completion_result or dict(done=False,reasons={},inputs={}),**fields)


def step(state,event,phase,**extra):
    with records.locked(state):
        row=records.task(state,event['identity']['task_code'])
        if not records.belongs(row,event['identity']) or row.get('terminal_event')!=event['id']:
            raise ValueError('terminal replay lost exact task generation')
        journal=records.load(records.journal_path(state,event['id']))
        if journal.get('event_id')!=event['id']:raise ValueError('terminal replay journal changed')
        records.save(records.journal_path(state,event['id']),dict(journal,phase=phase,**extra))


def replay(state,event,repo,*,plan=None,completions=None,locks=None):
    from . import accounting
    from plan_evidence import TASKS
    from .locks import retire_exact
    with records.locked(state):
        row=records.task(state,event['identity']['task_code'])
        if not records.belongs(row,event['identity']):raise ValueError('new task generation defeats old terminal replay')
        if row.get('terminal_event') is None:
            if row!=event['task_before']:raise ValueError('interrupted terminal prepare has foreign task bytes')
            records.save(records.member(state,'task-leases/'+row['task_code']+'.json'),
                         dict(row,phase='closing',terminal_event=event['id'],pr=event['identity']['pr']))
        journal=records.load(records.journal_path(state,event['id']))
        if journal is None:
            journal=dict(schema='task-terminal-close/v1',event_id=event['id'],phase='closing',
                         drain=event['drain'])
            records.save(records.journal_path(state,event['id']),journal)
        already_closed=journal.get('phase')=='closed'
        if not already_closed:
            projections.retire(state,event)
            claims.retire(state,event)
    if already_closed:
        notifications.emit(state,event,accounting.commit(state,event))
        observed=completion.observe(state,row['task_code'],repo,plan,completions)
        return result(event,'closed',journal.get('count'),observed,accounting=journal.get('accounting'))
    retired=accounting.retire(state,event)
    if retired['status']!='ok':return result(event,'held',reason=retired['status'])
    step(state,event,'projections-retired')
    expected=[dict(value,pr=event['identity']['pr'],task_generation=event['identity']['generation'],
                   packet_sha256=event['identity']['packet_sha256']) for value in event['task_before'].get('lock_rows',[])]
    retirement=retire_exact(Path(locks or event['task_before'].get('lock_directory') or TASKS/'locks'),event,expected,state=state)
    if retirement.get('held'):return result(event,'held',reason=retirement['held'])
    step(state,event,'locks-retired')
    counted=accounting.commit(state,event)
    step(state,event,'accounted',count=counted.get('count'),accounting=counted)
    notifications.emit(state,event,counted)
    observed=completion.observe(state,event['identity']['task_code'],repo,plan,completions)
    with records.locked(state):
        current=records.task(state,event['identity']['task_code'])
        if not records.belongs(current,event['identity']) or current.get('terminal_event')!=event['id']:
            raise ValueError('terminal task changed before final close')
        initial=records.member(state,'initial-publications/'+current['task_code']+'.json')
        job=records.load(initial)
        settlement=event['initial_publication']
        if job!=settlement['after']:
            if job!=settlement['before']:raise ValueError('foreign initial publication preimage retained')
            if settlement['after'] is not None:records.save(initial,settlement['after'])
        records.save(records.member(state,'task-leases/'+current['task_code']+'.json'),
                     dict(current,phase='released',terminal=event['identity']['terminal']))
        records.save(records.member(state,'choose-task-terminal-needed'),dict(event_id=event['id']))
    step(state,event,'closed',completion=observed)
    return result(event,'closed',counted.get('count'),observed,accounting=counted)


def close_pr(state,pr,repo,*,plan=None,completions=None,locks=None):
    if os.environ.get('BALOOT2_SHADOW','1')!='0':return dict(status='held',reason='terminal preview refuses writes',count=None)
    state=records.root(state)
    try:
        row=candidates(state,int(pr))
        if not row.get('terminal_event'):
            from .local_projections import recover_working
            from .source_profiles import require
            with records.locked(state):
                require(state,row)
                recovered=recover_working(state,row)
                if recovered['status']=='held':raise ValueError(recovered['reason'])
                row=recovered['row']
        event=prepared(state,row)
        if event is not None:
            return replay(state,event,repo,plan=plan,completions=completions,locks=locks)
        if row.get('terminal_event'):
            event=records.event(state,row['terminal_event'])
        else:
            observed=identity.observe(repo,int(pr));observed_at=monotonic()
            event=prepare(state,row,observed,observed_at)
        return replay(state,event,repo,plan=plan,completions=completions,locks=locks)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError) as error:
        return dict(status='held',reason=type(error).__name__+': '+str(error),count=None,terminal=None,
                    completion=dict(done=False,reasons={},inputs={}))


def sweep(state,repo,*,limit=20,plan=None,completions=None,locks=None):
    from observation_budget import deadline,ObservationTimeout
    if os.environ.get('BALOOT2_SHADOW','1')!='0':return dict(results=[],closed=0,held=0,status='shadow')
    state=records.root(state);results=[];paths=sorted(records.member(state,'task-leases').glob('*.json'))
    cursor_path=records.member(state,'.task-close/sweep.json');cursor=records.load(cursor_path) or {}
    names=[p.name for p in paths];start=next((i+1 for i,n in enumerate(names) if n==cursor.get('last')),0)
    cohort=(paths[start:]+paths[:start])[:max(1,min(100,int(limit)))];end=monotonic()+20
    for path in cohort:
        if monotonic()>=end:break
        try:
            row=records.load(path);pr=row.get('pr')
            if pr is None:
                intent=records.load(records.member(state,f'pr-creations/{row["task_code"]}-{row["generation"]}.json'))
                if intent is not None:
                    from repair_lifecycle.creation_transport import created
                    pr=created(intent)
            if pr is not None and (row.get('phase')!='released' or row.get('terminal_event')):
                with deadline(min(5,max(.01,end-monotonic()))):
                    results.append(close_pr(state,pr,repo,plan=plan,completions=completions,locks=locks))
        except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError,ObservationTimeout) as error:
            results.append(dict(status='held',reason=type(error).__name__+': '+str(error)))
        with records.locked(state):records.save(cursor_path,dict(last=path.name))
    return dict(results=results,closed=sum(r['status']=='closed' for r in results),held=sum(r['status']!='closed' for r in results))
