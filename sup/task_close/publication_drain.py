"""Terminal run/reference barrier consumes original code-owned local Task GO."""
from . import records,run_custody,producer_binding
from repair_lifecycle.records import digest


def local(state,row,publications):
    """Completed labels alone never prove child or unrelated-reference death.

    Remote admission/census requires its authenticated transport; importing a
    local-only registry entry or worker JSON cannot grant a local exemption.
    No run, lock or process is deleted, signalled, or unlocked here.
    """
    captures=[];idle={};observations={};refusals=[]
    for value in publications:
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
        return dict(status='drained',scope='no-admitted-go',registry_ids=[],runs=[],pre_go_refusals=refusals)
    result=run_custody.drained(state,captures,idle_actors=list(idle.values()),current_reader=True,anchors=anchors)
    if result['status']!='drained':
        raise ValueError('task publisher is live or unknown: complete run/reference census held')
    result['pre_go_refusals']=refusals
    return result
