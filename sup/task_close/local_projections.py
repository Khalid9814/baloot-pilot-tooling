"""Central actual-actor working projection uses the shared Task/claim mutex.

The caller holds that mutex. Path, actor, beforeimage and staged inode are
retained before rename; replay accepts only the exact staged afterimage.
"""
import re
import os
import uuid
from pathlib import Path
import psutil
from repair_lifecycle.records import lease_identity,read,digest
from . import records,local_projection_receipts as local


def actor(pid):
    if type(pid) is not int or pid not in {os.getpid(),*(p.pid for p in psutil.Process().parents())}:
        raise ValueError('working actor must be the actual local ancestor')
    return dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                created=psutil.Process(pid).create_time())


def image(path):
    value=local.capture(path.parent,path.name)
    return None if value is None else local.validate(value)


def binding(state,pr,pid,generation,holder):
    from .capability import _find,admit_locked,ENDPOINT,MARKER,_task_identity
    task=_find(state,pr);who=actor(pid)
    if generation:
        claim=lease_identity(state,pr,dict(host='khalidWorks',pid=pid,generation=generation))
        if claim['identity']!=who:raise ValueError('working claim process changed')
        if task is not None:
            admit_locked(state,pr,ENDPOINT)
            expected=dict(schema='task-claim-capability/v1',protocol='task-publication-v1',claim=claim,
                          task=_task_identity(task))
            if records.load(records.member(state,f'claimlock-{pr}/'+MARKER))!=expected:
                raise ValueError('working actual claim lacks Task GO capability')
    else:
        if task is None or holder!=records.context(task) or task['host']!='khalidWorks' or who!=holder['identity']:
            raise ValueError('working initial holder differs')
        claim=None
    if task is not None:
        records.current(state,task['task_code'],task['generation'])
        if task.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task working requires reconciliation')
        from .source_profiles import require
        require(state,task)
    return task,dict(host='khalidWorks',identity=who,claim=claim)


def _target(row,relative):
    hits=[v for v in row.get('projections',[]) if v.get('host','khalidWorks')=='khalidWorks' and v['path']==relative]
    if len(hits)>1:raise ValueError('ambiguous local working projection')
    if hits:local.validate(hits[0])
    return hits[0] if hits else None


def _intent(path,task,value):
    keys={'schema','task_code','generation','pr','owner','before','before_target','after','stage','installed','phase'}
    if (not isinstance(value,dict) or set(value)!=keys or value['schema']!='task-local-working/v2' or
            value['task_code']!=task['task_code'] or value['generation']!=task['generation'] or
            type(value['pr']) is not int or value['pr']<=0 or value['phase'] not in ('prepared','done') or
            not re.fullmatch(r'\.working-stage-[0-9a-f]{32}',str(value['stage'])) or
            not isinstance(value['owner'],dict) or value['owner'].get('host')!='khalidWorks' or
            path.stem!=digest(dict(task_code=value['task_code'],generation=value['generation'],pr=value['pr'],owner=value['owner']))):
        raise ValueError('legacy or conflicting local working intent requires reconciliation')
    for key in ('before','after','installed'):
        if value[key] is not None:local.validate(dict(path='working-'+str(value['pr']),**value[key]))
    if value['after'] is None or value['phase']=='done' and value['installed'] is None:
        raise ValueError('working stage/installed identity missing')
    if value['before_target'] is not None:
        if value['before_target']['path']!='working-'+str(value['pr']):raise ValueError('working prior target differs')
        local.validate(value['before_target'])
    if value['before'] is not None and (value['before_target'] is None or local.validate(value['before_target'])!=value['before']):
        raise ValueError('working beforeimage lacks captured ownership')
    return value


def _installed(state,task,path,intent):
    relative='working-'+str(intent['pr']);target=records.member(state,relative)
    current=image(target);stage=records.member(state,intent['stage'])
    staged=image(stage)
    if staged is not None:
        if staged!=intent['after'] or current!=intent['before']:
            raise ValueError('foreign working stage/preimage retained')
        raise ValueError('retained working stage '+intent['stage']+' needs actual owner completion before rename')
    if current is None:raise ValueError('prepared working installed image missing; reconciliation required')
    if intent['installed'] is None:
        # rename changes ctime. Only this already retained staged inode may
        # establish its post-rename stamp, never a fresh same-bytes inode.
        keys=('sha256','device','inode','size','mtime_ns')
        if (any(current[k]!=intent['after'][k] for k in keys) or
                current['ctime_ns']<intent['after']['ctime_ns']):
            raise ValueError('foreign working replacement retained')
        intent=dict(intent,installed=current);records.save(path,intent)
    elif current!=intent['installed']:raise ValueError('working installed inode changed')
    value=dict(path=relative,**intent['installed']);previous=_target(task,relative)
    if previous!=intent['before_target'] and previous!=value:
        raise ValueError('working canonical projection changed after intent')
    projections=[v for v in task.get('projections',[]) if not (v.get('host','khalidWorks')=='khalidWorks' and v['path']==relative)]+[value]
    history=list(task.get('local_projection_holders',[]))
    entry=dict(pr=intent['pr'],owner=intent['owner'],target=value,after=intent['installed'])
    if entry not in history:
        if len(history)>=32:raise ValueError('local working handoff requires reconciliation')
        history.append(entry)
    local.check_count(projections)
    updated=dict(task,projections=projections,local_projection_holders=history)
    records.save(records.member(state,'task-leases/'+task['task_code']+'.json'),updated)
    records.save(path,dict(intent,phase='done'))
    return updated,value


def _recover(state,row,skip=None):
    if records.task(state,row['task_code'])!=row:raise ValueError('working recovery Task changed')
    if row.get('effect_protocol')!='task-publication-v1':raise ValueError('legacy Task working reconciliation required')
    local.check_count(row.get('projections',[]))
    directory=records.member(state,'.task-close/local-working');recovered=[]
    paths=sorted(directory.glob('*'))
    if len(paths)>4096:raise ValueError('working intent census exceeds bound')
    for path in paths:
        if not re.fullmatch(r'[0-9a-f]{64}\.json',path.name):raise ValueError('unknown local working intent retained')
        value=records.load(path,65536)
        if not isinstance(value,dict):raise ValueError('unknown local working intent retained')
        same_task=value.get('task_code')==row['task_code']
        same_pr=row.get('pr') is not None and value.get('pr')==row['pr']
        if not same_task and not same_pr:continue
        if not same_task or value.get('generation')!=row['generation']:
            if value.get('phase')!='done':raise ValueError('foreign generation prepared working intent retained')
            continue
        value=_intent(path,row,value)
        if path.stem==skip:continue
        if value['phase']=='done':continue
        row,_=_installed(state,row,path,value);recovered.append(path.stem)
    return dict(status='recovered' if recovered else 'clear',row=row,intents=recovered)


def recover_working(state,row):
    """Metadata-only; caller holds claim mutex and MUST honor held/reload row.

    A prepared owned stage before rename remains held for actual-owner
    completion/reconciliation. Recovery neither renames/deletes nor grants GO.
    """
    try:return _recover(state,row)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
        return dict(status='held',reason=str(error))


def working(state,pr,pid,generation=None,holder=None):
    task,owner=binding(state,pr,pid,generation,holder)
    path=records.member(state,'working-'+str(pr));current=image(path)
    if task is None:
        raw=read(path,65536)
        if raw is not None and raw.strip()!=str(pid).encode():raise ValueError('foreign legacy working retained')
        if raw is None:write(state,path,(str(pid)+'\n').encode())
        return dict(status='legacy',pr=pr)
    key=digest(dict(task_code=task['task_code'],generation=task['generation'],pr=pr,owner=owner))
    task=_recover(state,task,skip=key)['row']
    intent_path=records.member(state,'.task-close/local-working/'+key+'.json')
    intent=records.load(intent_path,65536);target=_target(task,path.name)
    if intent is None:
        if current is not None and (target is None or local.validate(target)!=current):
            raise ValueError('foreign working preimage retained')
        history=task.get('local_projection_holders',[])
        if current is not None and not any(v['target']==target and v['after']==current for v in history):
            raise ValueError('working preimage has no positive recorded actor')
        if len(history)>=32:raise ValueError('local working handoff requires reconciliation')
        local.check_count(task.get('projections',[])+([] if target is not None else [dict(path=path.name)]))
        stage=records.member(state,'.working-stage-'+uuid.uuid4().hex)
        write(state,stage,(str(pid)+'\n').encode())
        intent=dict(schema='task-local-working/v2',task_code=task['task_code'],generation=task['generation'],
                    pr=pr,owner=owner,before=current,before_target=target,after=image(stage),stage=stage.name,
                    installed=None,phase='prepared')
        records.save(intent_path,intent)
    intent=_intent(intent_path,task,intent)
    if intent['owner']!=owner or intent['pr']!=pr:raise ValueError('working intent binding changed')
    if intent['phase']=='done':
        if current!=intent['installed']:raise ValueError('foreign working replacement retained')
        value=dict(path=path.name,**intent['installed']);local.validate(value)
        if target!=value or not any(v['target']==value and v['owner']==owner and v['after']==intent['installed'] for v in task.get('local_projection_holders',[])):
            raise ValueError('working completed canonical receipt changed')
        return dict(status='registered',target=value,owner=owner)
    stage=records.member(state,intent['stage'])
    staged=image(stage)
    if staged is not None:
        if current!=intent['before'] or staged!=intent['after']:raise ValueError('working stage/preimage inode changed')
        os.replace(stage,path);sync(state)
    task,value=_installed(state,task,intent_path,intent)
    return dict(status='registered',target=value,owner=owner)


def cleanup(state,pr,pid,generation=None,holder=None):
    task,owner=binding(state,pr,pid,generation,holder)
    path=records.member(state,'working-'+str(pr));current=image(path)
    if task is None:
        if current is None:return True
        if read(path,65536).strip()!=str(pid).encode():raise ValueError('foreign legacy exit marker retained')
        path.unlink();sync(state);return True
    task=_recover(state,task)['row'];current=image(path)
    if current is None:return True
    matches=[v for v in task.get('local_projection_holders',[]) if v['pr']==pr and v['owner']==owner and v['after']==current]
    if not matches:raise ValueError('exit working marker lost exact actor/inode')
    targets=[v['target'] for v in matches]
    local.retire(state,targets);return True


def sync(directory):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def write(state,path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    sync(state)
