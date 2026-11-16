"""Code-owned proof that an actual local child was reaped before any Task GO."""
import os
import subprocess
from . import records,run_custody
from repair_lifecycle.records import digest


def member(state,key):
    if not isinstance(key,str) or len(key)!=32 or any(c not in '0123456789abcdef' for c in key):
        raise ValueError('exact publication refusal identity required')
    return records.member(state,'.task-close/task-effect-refused/'+key+'.json')


def body(value,code):
    return dict(schema='task-effect-refused-before-go/v1',scope='local-only',
        publication_id=value['id'],task_code=value['task_code'],generation=value['generation'],
        packet_sha256=value['packet_sha256'],pr=value['pr'],group=value['group'],
        publisheridentity=run_custody.identity(value['identity']),
        coordinatoridentity=run_custody.identity(value['coordinator']),
        source_profile_sha256=value['source_profile_sha256'],exit_code=code)


def before_go(state,value,process):
    """Only the actual sender/reaper can retain this original refusal proof.

    A partially published GO or missing run custody after GO is uncertain. No
    caller Boolean, exit-code JSON, absent receipt or remote PID grants proof.
    """
    from .publishers import identity,group_stopped
    if (not isinstance(process,subprocess.Popen) or process.pid!=value['identity']['pid'] or
            process.poll() is None or type(process.returncode) is not int or
            run_custody.identity(identity(os.getpid()))!=run_custody.identity(value['coordinator']) or
            value.get('host')!='khalidWorks' or not group_stopped(value['group'])):
        return False
    with records.locked(state):
        path=records.member(state,'task-publications/'+value['generation']+'/'+value['id']+'.json')
        current=records.load(path)
        go=records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json'))
        if current!=value or current.get('phase')!='registered' or 'run_custody' in current or go is not None:
            return False
        proof=body(current,process.returncode);target=member(state,current['id']);old=records.load(target)
        if old is not None and old!=proof:raise ValueError('original no-GO refusal proof conflicts')
        if old is None:records.save(target,proof)
        records.save(path,dict(current,phase='refused-before-go',code=process.returncode,refusal_sha256=digest(proof)))
    return True


def refusal(state,row,value):
    """Replay a retained actual reaper proof; absence alone is never evidence."""
    from .publishers import group_stopped
    proof=records.load(member(state,value['id']))
    if proof is None:return None
    if (not isinstance(proof,dict) or type(proof.get('exit_code')) is not int or
            proof!=body(value,proof['exit_code']) or value.get('host')!='khalidWorks' or
            value.get('phase') not in ('registered','refused-before-go') or 'run_custody' in value or
            value.get('source_profile_sha256')!=row['source_profile_ref']['digest'] or
            value.get('refusal_sha256',digest(proof))!=digest(proof) or
            any(proof.get(k)!=v for k,v in (('task_code',row['task_code']),
                ('generation',row['generation']),('packet_sha256',records.packet(row)))) or
            records.load(records.member(state,'.task-close/task-effect-go/'+value['id']+'.json')) is not None or
            run_custody.publisher_live(value['identity']) or not group_stopped(value['group'])):
        raise ValueError('original pre-GO refusal proof differs or execution is unknown')
    return proof
