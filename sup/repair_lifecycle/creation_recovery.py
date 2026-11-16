"""Central Task-holder handoff; original creation provenance is never rewritten."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from contextlib import contextmanager
from contextvars import ContextVar

_ACTIVE_RUN=ContextVar("initial_recovery_run",default=None)
from . import creation_records as records
from .records import read, digest


def inherited_run_fds():
    """Only the descriptor owned by this admission scope, never an env/JSON FD."""
    value=_ACTIVE_RUN.get()
    if value is None:return ()
    fd,device,inode=value;identity=os.fstat(fd)
    if not stat.S_ISREG(identity.st_mode) or (identity.st_dev,identity.st_ino)!=(device,inode):
        raise ValueError('initial recovery resource descriptor changed')
    return (fd,)


class Busy(ValueError):
    """Known live or uncertain custody is a wait, not another publication attempt."""


def projection(row):
    return dict(task_code=row['task_code'], generation=row['generation'], host=row['host'],
                identity={k:row['identity'][k] for k in ('pid','boot','created')},
                packet_sha256=hashlib.sha256(row['packet'].encode()).hexdigest(),
                branch=row['branch'], run=row.get('run'))


def chain(task, original, current, request_sha):
    """Only the retained central Task history authorizes a different holder."""
    cursor=original
    history=task.get('creation_handoffs',[])
    if not isinstance(history,list) or len(history)>32:raise ValueError('invalid Task recovery history')
    for entry in history:
        if entry.get('before')!=cursor:continue
        if entry.get('creation_request_sha256')!=request_sha:
            raise ValueError('creation recovery provenance differs')
        after=entry['after']
        if {k:v for k,v in cursor.items() if k not in ('host','identity')} != {k:v for k,v in after.items() if k not in ('host','identity')}:
            raise ValueError('creation recovery changed Task authority')
        cursor=after
    if cursor!=current:raise ValueError('current task holder has no retained creation handoff')


def current(state, row, req, pr):
    original=records.request(row['request']);records.validate(row,original)
    if any(req[k]!=original[k] for k in records.FIELDS-{'host','pid','boot','created'}):
        raise ValueError('creation intent identity differs; preserve custody')
    actual=records.lease(state,req,pr=pr)
    if actual!=row['lease']:
        task=records.load(records.directory(state,'task-leases')/(req['task_code']+'.json'))
        chain(task,row['lease'],actual,row['request_sha256'])
    return actual


def _no_publisher(state, pr):
    """Inspect only this known PR; never retire another claim or publication."""
    from claim_identity import dead
    for name in (f'publication-{pr}.json',f'claimlock-{pr}/identity.json'):
        path=state/name
        if path.parent.is_symlink():raise Busy('publication/claim custody is uncertain')
        raw=read(path,65536)
        if raw is None:
            if name.startswith('claimlock') and (path.parent.exists() or path.parent.is_symlink()):
                raise Busy('claim identity is unavailable')
            continue
        row=json.loads(raw)
        if name.startswith('publication'):
            host,saved=row['host'],row['identity']
        else:
            holder=read(path.parent/'holder',1024)
            if holder is None:raise Busy('claim holder is unavailable')
            host,pid=holder.decode().split();saved=row
            if saved.get('pid')!=int(pid):raise Busy('claim identity differs')
        if not dead(state,host,saved):raise Busy('publication/claim is live or unknown')
    working=state/f'working-{pr}'
    if working.exists() or working.is_symlink():
        # Claim retirement remains the existing claim protocol's responsibility.
        raise Busy('working projection requires exact claim retirement before Task handoff')


def no_publisher(state, pr):
    try:_no_publisher(state,pr)
    except OSError as error:raise Busy('publication/claim custody is unreadable') from error


@contextmanager
def admission(state,job,observed,pid):
    """Run EX precedes fetch/stage/lock effects, without holding claim mutex."""
    import psutil
    from claim_identity import dead
    from resource_lifetime import lock_path
    state=Path(state)
    if os.environ.get('BALOOT_HOST','khalidWorks')!='khalidWorks' or type(pid) is not int or pid<=0:
        raise ValueError('initial recovery requires the central current process')
    try:
        if pid not in {os.getpid(),*(p.pid for p in psutil.Process().parents())}:
            raise Busy('recovery owner is not the invoking process ancestor')
        process=psutil.Process(pid)
        identity=dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                      created=process.create_time(),observed=time.time())
        if process.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD):raise Busy('recovery owner is not alive')
    except psutil.Error as error:raise Busy('recovery owner identity unavailable') from error
    same_holder=observed['host']=='khalidWorks' and all(observed['identity'].get(k)==identity[k] for k in ('pid','boot','created'))
    if not same_holder and not dead(state,observed['host'],observed['identity']):
        raise Busy('previous Task holder is live or unknown')
    fd=None
    try:
        try:
            run=Path(job['values']['W']);lockfile=lock_path(run)
            if lockfile.is_symlink() or not lockfile.is_file():raise Busy('run lifetime custody is unavailable')
            fd=os.open(lockfile,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
            if not stat.S_ISREG(os.fstat(fd).st_mode):raise Busy('run lifetime lock is not regular')
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error:raise Busy('run lifetime is occupied or unreadable') from error
        from .creation import locked
        with locked(state):
            if records.load(state/'task-leases'/(job['task_code']+'.json'))!=observed:
                raise Busy('Task custody changed before recovery effects')
            if records.load(state/'initial-publications'/(job['task_code']+'.json'))!=job:
                raise Busy('initial publication changed before recovery effects')
            publisher(state,observed)
        # No serialized switch bypasses this scope. The closure is local and
        # invoked only after current authority, while this exact FD remains EX.
        # Network/authority errors keep their existing retry classification.
        saved=os.fstat(fd);token=_ACTIVE_RUN.set((fd,saved.st_dev,saved.st_ino))
        try:yield lambda:_transfer(state,job,observed,identity,same_holder)
        finally:_ACTIVE_RUN.reset(token)
    finally:
        if fd is not None:os.close(fd)


def handoff(state,job,observed,pid):
    with admission(state,job,observed,pid) as commit:return commit()


def publisher(state,task):
    from .creation_transport import created
    intentpath=state/'pr-creations'/(task['task_code']+'-'+task['generation']+'.json')
    if intentpath.parent.is_symlink():raise ValueError('symlink creation custody directory')
    from task_close.records import current
    current(state,task['task_code'],task['generation'])
    from task_close.publishers import drain_unbound
    drain_unbound(state,task)
    intent=records.load(intentpath);request_sha=None
    if intent is not None:
        records.validate(intent,records.request(intent['request']))
        pr=created(intent) # Missing/unknown command outcome cannot authorize recovery.
        chain(task,intent['lease'],projection(task),intent['request_sha256'])
        if task.get('pr') not in (None,pr):raise ValueError('creation PR differs from Task binding')
        no_publisher(state,pr);request_sha=intent['request_sha256']
    elif task.get('pr') is not None:
        no_publisher(state,task['pr'])
    return request_sha


def _transfer(state,job,observed,identity,same_holder):
    import psutil
    from claim_identity import dead
    from .creation import locked
    run=Path(job['values']['W']);pid=identity['pid']
    with locked(state):
        path=state/'task-leases'/(job['task_code']+'.json');task=records.load(path)
        if task!=observed:raise Busy('Task custody changed during recovery admission')
        initial=records.load(state/'initial-publications'/(job['task_code']+'.json'))
        if initial!=job:raise Busy('initial publication changed during recovery admission')
        before=projection(task)
        if (task['generation']!=job['generation'] or task.get('run')!=str(run) or
                before['packet_sha256']!=job['packet_sha256'] or task['branch']!=job['values']['TASK_WORK_BRANCH'] or
                task.get('phase') not in ('branching','recovery-required','bound')):
            raise ValueError('initial recovery Task/packet/run authority changed')
        if not same_holder and not dead(state,task['host'],task['identity']):raise Busy('previous Task holder is not positively dead')
        try:
            if psutil.Process(pid).create_time()!=identity['created']:raise Busy('recovery process changed')
        except psutil.Error as error:raise Busy('recovery process is unavailable') from error
        if same_holder:return task
        request_sha=publisher(state,task)
        history=list(task.get('creation_handoffs',[]))
        if len(history)>=32:raise ValueError('Task recovery history requires supervisor reconciliation')
        changed=dict(task,host='khalidWorks',identity=identity)
        target=dict(job,values=dict(job['values'],TASK_LEASE_RECORD=json.dumps(changed)))
        history.append(dict(before=before,after=projection(changed),creation_request_sha256=request_sha,
                            job_before_sha256=digest(job),job_after_sha256=digest(target)))
        changed['creation_handoffs']=history
        # The context projection needs only the stable holder tuple. Keep
        # history in central custody, not recursively inside job values.
        changed['creation_transfer']=dict(job_before=job,job_after=target,task_target_sha256=digest(changed))
        records.save(path,changed)
        return settle(state,task['task_code'])


def settle(state, sid):
    """Caller holds claim mutex. Finish only exact retained old→target bytes."""
    state=Path(state);path=state/'task-leases'/(sid+'.json');task=records.load(path)
    if not isinstance(task,dict):raise ValueError('current Task lease unavailable')
    from task_close.records import current
    current(state,sid,task['generation'])
    pending=task.get('creation_transfer')
    if pending is None:return task
    target={k:v for k,v in task.items() if k!='creation_transfer'}
    if not isinstance(pending,dict) or digest(target)!=pending.get('task_target_sha256'):
        raise ValueError('Task handoff target changed; preserve custody')
    jobpath=state/'initial-publications'/(sid+'.json');job=records.load(jobpath)
    if job not in (pending['job_before'],pending['job_after']):
        raise ValueError('initial publication changed during Task handoff; preserve custody')
    records.save(jobpath,pending['job_after'])
    records.save(path,target)
    return target


def holder_context(task):
    return dict(task_code=task['task_code'],generation=task['generation'],host=task['host'],
                identity={k:task['identity'][k] for k in ('pid','boot','created')})


def require_holder(state, sid, context):
    """Caller holds mutex; no old-generation message can mutate handed-off work."""
    task=settle(state,sid)
    if not task.get('creation_handoffs'):return task # Original pre-handoff API compatibility.
    expected=holder_context(task)
    if context!=expected:raise ValueError('current Task recovery holder context required')
    if task['host']!='khalidWorks':raise ValueError('current recovery holder must be central')
    import psutil
    try:
        pid=expected['identity']['pid']
        if pid not in {os.getpid(),*(p.pid for p in psutil.Process().parents())}:
            raise ValueError('Task mutation is not from current holder process')
        if (psutil.Process(pid).create_time()!=expected['identity']['created'] or
                Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=expected['identity']['boot']):
            raise ValueError('current Task recovery process identity changed')
    except psutil.Error as error:raise ValueError('current Task recovery process unavailable') from error
    return task
