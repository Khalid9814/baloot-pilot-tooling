"""Actual task publishers register before GO; unknown execution retains custody."""
import os
from pathlib import Path
import signal
import subprocess
import time
import uuid
import psutil
from . import records
from repair_lifecycle.records import digest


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
        if value.get('phase')!='completed' and not stopped(state,value['host'],value['identity'],value.get('group')):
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
        if value.get('phase')!='completed' and not stopped(state,value['host'],value['identity'],value.get('group')):
            raise ValueError('Task recovery publisher is live or unknown')
        publications.append(value)
    from .publication_drain import local as run_drain
    run_drain(state,row,publications)
    return True
