"""Terminal run/reference barrier consumes original code-owned local Task GO."""
import re
from . import records,run_custody,producer_binding
from repair_lifecycle.records import digest


def local(state,row,publications):
    """Completed labels alone never prove child or unrelated-reference death.

    Remote admission/census requires its authenticated transport; importing a
    local-only registry entry or worker JSON cannot grant a local exemption.
    No run, lock or process is deleted, signalled, or unlocked here.
    """
    captures=[];idle={};observations={};refusals=[];worker_sessions=[]
    for value in publications:
        if value.get('host')=='sknana':
            if value.get('phase')=='completed' and 'worker_refusal' in value:
                refusal=value['worker_refusal']
                if (not isinstance(refusal,dict) or
                        records.load(records.member(state,'.task-close/worker-refusals/'+value['id']+'.json'))!=refusal or
                        records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json')) is not None or
                        records.load(records.member(state,'.task-close/worker-completions/'+value['id']+'.json')) is not None or
                        refusal.get('schema')!='worker-task-refusal/v1' or
                        refusal.get('publication_id')!=value['id'] or
                        refusal.get('task_code')!=row['task_code'] or
                        refusal.get('generation')!=row['generation'] or
                        refusal.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
                        refusal.get('worker_peer')!=value.get('worker_session',{}).get('peer') or
                        value.get('code')!=75 or
                        refusal.get('sha256')!=digest({k:v for k,v in refusal.items() if k!='sha256'})):
                    raise ValueError('worker pre-GO refusal identity differs')
                refusals.append(dict(id=value['id'],sha256=digest(refusal)))
                continue
            completion=value.get('worker_completion')
            go=records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json'))
            if (value.get('phase')!='completed' or not isinstance(completion,dict) or
                    records.load(records.member(state,'.task-close/worker-completions/'+value['id']+'.json'))!=completion or
                    completion.get('schema')!='worker-task-completion/v1' or
                    completion.get('scope')!='authenticated-worker-session/v1' or
                    completion.get('publication_id')!=value['id'] or
                    completion.get('task_code')!=row['task_code'] or
                    completion.get('generation')!=row['generation'] or
                    completion.get('packet_sha256')!=records.packet(row) or
                    completion.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
                    completion.get('run_custody_id')!=value.get('run_custody_id') or
                    completion.get('exit_code')!=value.get('code') or
                    completion.get('worker_peer')!=value.get('worker_session',{}).get('peer') or
                    completion.get('sha256')!=digest({k:v for k,v in completion.items() if k!='sha256'}) or
                    not isinstance(go,dict) or go.get('scope')!='authenticated-worker-session/v1' or
                    go.get('schema')!='task-effect-go/v1' or
                    go.get('publication_id')!=value['id'] or go.get('run_custody_id')!=value.get('run_custody_id') or
                    go.get('task_code')!=row['task_code'] or go.get('generation')!=row['generation'] or
                    go.get('packet_sha256')!=records.packet(row) or go.get('kind')!=value.get('kind') or
                    go.get('pr')!=value.get('pr') or go.get('publisheridentity')!=value.get('identity') or
                    go.get('group')!=value.get('group') or
                    go.get('token_sha256')!=value.get('worker_session',{}).get('token_sha256') or
                    go.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
                    go.get('worker_peer')!=completion.get('worker_peer')):
                raise ValueError('worker Task GO/completion session is not drain-compatible')
            if value.get('kind')=='projection':
                settlement=value.get('projection_settlement')
                if (not isinstance(settlement,dict) or settlement.get('schema')!='worker-projection-settlement/v1' or
                        settlement.get('status')!='settled' or
                        records.load(records.member(state,'.task-close/worker-settlements/'+value['id']+'.json'))!=settlement or
                        settlement.get('publication_id')!=value['id'] or
                        settlement.get('task_code')!=row['task_code'] or
                        settlement.get('generation')!=row['generation'] or
                        settlement.get('packet_sha256')!=records.packet(row) or
                        settlement.get('run_custody_id')!=value.get('run_custody_id') or
                        settlement.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
                        settlement.get('sha256')!=digest({k:v for k,v in settlement.items() if k!='sha256'}) or
                        not re.fullmatch('[0-9a-f]{64}',str(settlement.get('result_sha256',''))) or
                        not isinstance(settlement.get('projections'),list) or
                        [target.get('path') for target in settlement['projections'] if isinstance(target,dict)]!=go.get('paths') or
                        any(not isinstance(target,dict) or target.get('host')!='sknana' or
                            target.get('task_code')!=row['task_code'] or target.get('generation')!=row['generation']
                            for target in settlement.get('projections',[])) or
                        settlement.get('worker_peer')!=completion.get('worker_peer')):
                    raise ValueError('worker projection lacks exact central settlement')
            worker_sessions.append(dict(publication_id=value['id'],run_custody_id=value['run_custody_id'],
                source_profile_sha256=completion['source_profile_sha256'],completion_sha256=completion['sha256'],
                worker_peer=completion['worker_peer']))
            continue
        if 'run_custody' not in value:
            from .publication_abort import refusal
            proof=refusal(state,row,value)
            if proof is None:raise ValueError('Task publisher has no original GO or retained pre-GO refusal')
            refusals.append(dict(id=value['id'],sha256=digest(proof)))
            continue
        capture=value.get('run_custody');binding=value.get('producer_binding')
        if (not isinstance(capture,dict) or not isinstance(binding,dict) or
                value.get('host')!='khalidWorks' or capture.get('host')!='khalidWorks' or
                value.get('producer_binding_sha256')!=digest(binding) or
                value.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
                binding.get('source_profile_digest')!=row['source_profile_ref']['digest']):
            raise ValueError('Task publisher lacks admitted local GO/run/source custody')
        observed=run_custody.registered(state,capture)
        for key,expected in (('task_code',row['task_code']),('generation',row['generation']),
                             ('packet_sha256',records.packet(row)),('pr',value.get('pr'))):
            if observed.get(key)!=expected:
                raise ValueError('publisher run custody differs from canonical Task')
        if (observed['publisheridentity']!=run_custody.identity(value['identity']) or
                observed['actoridentity']!={key:binding['actor'][key] for key in ('pid','boot','created')} or
                observed['group']!=value.get('group')):
            raise ValueError('publisher/actor/session differs from original GO')
        go=records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json'))
        if (not isinstance(go,dict) or go.get('schema')!='task-effect-go/v1' or
                go.get('scope')!='local-only' or go.get('publication_id')!=value['id'] or
                go.get('run_custody_id')!=observed['id'] or go.get('kind')!=value['kind'] or
                any(go.get(key)!=observed[key] for key in ('task_code','generation','packet_sha256','pr',
                                                         'publisheridentity','actoridentity')) or
                go.get('source_profile_sha256')!=value['source_profile_sha256']):
            raise ValueError('publisher original code-owned Task GO receipt differs')
        captures.append(observed)
        actor=observed['actoridentity']
        if run_custody.publisher_live(actor):
            key=digest(binding)
            if key not in observations:observations[key]=producer_binding.observe_idle(binding)
            actual=observations[key]
            if actual!=actor:raise ValueError('idle Task GO controller identity changed')
            idle[digest(actor)]=actor
    anchors=[]
    if row.get('run') is not None:
        from .canonical_run import registered,source
        anchor=registered(state,row);anchors=[row];binding=source(row);actor=anchor['actoridentity']
        if run_custody.publisher_live(actor):
            actual=producer_binding.observe_idle(binding)
            if actual!=actor:raise ValueError('original canonical controller identity changed')
            idle[digest(actor)]=actor
    if not captures and not anchors:
        return dict(status='drained',scope='authenticated-worker-sessions' if worker_sessions else 'no-admitted-go',
                    registry_ids=[],runs=[],pre_go_refusals=refusals,worker_sessions=worker_sessions)
    result=run_custody.drained(state,captures,idle_actors=list(idle.values()),current_reader=True,anchors=anchors)
    if result['status']!='drained':
        raise ValueError('task publisher is live or unknown: complete run/reference census held')
    result['pre_go_refusals']=refusals;result['worker_sessions']=worker_sessions
    return result
