"""Code-owned supervisor task producer; no CLI/model JSON becomes authority.

Call publish_task only inside the reviewed landed supervisor wrapper. The
capability is for read-only probing, never staging, activation or an agent.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from types import SimpleNamespace
import psutil
from health_parts.merge_rollout_contract import digest,encoded,hex_value
from health_parts.merge_probe_context import observe_source,regular,verified_landing

LIFETIME=300
SEALS=fcntl.F_SEAL_SEAL|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_GROW|fcntl.F_SEAL_WRITE


def entry_context(*, pr=None, product_repo=None):
    """Trusted taskenv is read afresh; never obtain base from HEAD/previous/CLI."""
    base=os.environ['TRUSTED_PR_BASE'];commit=os.environ['CANDIDATE_SHA']
    if not hex_value(base,40) or not hex_value(commit,40) or base==commit:
        raise ValueError('explicit task-specific trusted base and tooling candidate required')
    source=Path(os.environ['PILOT_SIZE_GIT_ROOT'])
    module=Path(__file__).resolve(strict=True)
    pilot=next((p for p in module.parents if p.name=='baloot-autopilot3'),None)
    if pilot is None:raise ValueError('probe task entry is not landed')
    generation=pilot.parent
    if generation.parent.name=='generations':deployment=generation.parents[1]
    elif generation.name=='current':deployment=Path(os.environ['AP3_DEPLOYMENT'])
    else:raise ValueError('probe task entry is outside immutable generation custody')
    current=verified_landing(deployment,commit)
    if not os.path.samefile(module,current/'baloot-autopilot3/sup/health_parts/merge_probe_task.py'):
        raise ValueError('task producer differs from the current attested source')
    receipt=json.loads(regular(deployment/'receipts'/(current.name+'.json')))
    roots={str(Path(path).parent) for path in receipt.get('companion_aliases',{}).values()}
    if len(roots)>1:raise ValueError('ambiguous landed task root')
    tasks=Path(next(iter(roots))) if roots else deployment/'runtime/codex-tasks'
    pr=str(pr) if pr is not None else os.environ['MERGE_PROBE_PR']
    if not re.fullmatch('[1-9][0-9]*',pr):raise ValueError('explicit probe PR required')
    return SimpleNamespace(trusted_base=base,tooling_commit=commit,source_root=source,
        deployment=deployment,state=deployment/'runtime/baloot-state',tasks=tasks,
        owner_checkpoint=tasks/'owner-answers.chain.tsv.checkpoint.json',pr=int(pr),
        product_repo=Path(product_repo if product_repo is not None else os.environ['MERGE_PROBE_REPO']),plan=tasks/'master-plan.json')


def process(pid):
    return dict(pid=pid,created=psutil.Process(pid).create_time(),
                boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip())


def identity(fd):
    row=os.fstat(fd)
    if not stat.S_ISREG(row.st_mode):raise ValueError('task descriptor/lease must be regular')
    return [row.st_dev,row.st_ino]


def read_descriptor(fd):
    if type(fd) is not int or fcntl.fcntl(fd,fcntl.F_GET_SEALS)!=SEALS:
        raise ValueError('immutable supervisor task descriptor required')
    size=os.fstat(fd).st_size
    if not 0<size<=16384:raise ValueError('task metadata exceeds the 16 KiB contract')
    raw=os.pread(fd,size+1,0)
    if len(raw)!=size:raise ValueError('incomplete supervisor task descriptor')
    value=json.loads(raw)
    if encoded(value)!=raw:raise ValueError('noncanonical supervisor task descriptor')
    return raw,value


def lease_write(fd,value):
    raw=encoded(value);os.ftruncate(fd,0)
    with os.fdopen(os.dup(fd),'wb',closefd=True) as out:
        out.seek(0);out.write(raw);out.flush();os.fsync(out.fileno())


def state_directory(state,expected):
    fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    row=os.fstat(fd)
    if digest(encoded([row.st_dev,row.st_ino]))!=expected:
        os.close(fd);raise ValueError('supervisor runtime directory replaced')
    return fd


def claim_consumption(state,nonce,task_sha256,expected_state):
    """O_EXCL serializes siblings sharing the same inherited flock description."""
    directory=state_directory(state,expected_state)
    try:
        fd=os.open('.merge-probe-consumed-'+nonce,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        with os.fdopen(fd,'wb') as out:
            out.write(encoded(dict(nonce=nonce,task_sha256=task_sha256)));out.flush();os.fsync(out.fileno())
        os.fsync(directory)
    finally:os.close(directory)


class Task:
    """Construction is not permission. Every use verifies live protected custody."""
    def __init__(self,descriptor,lease):self.descriptor,self.lease=descriptor,lease

    def check(self):
        raw,value=read_descriptor(self.descriptor)
        if set(value)!={'schema','purpose','nonce','source','observation','producer','issued','expires'}:
            raise ValueError('task descriptor fields differ')
        if value['schema']!=1 or value['purpose']!='merge-readonly-probe' or not hex_value(value['nonce'],64):
            raise ValueError('task purpose/identity differs; no stage or activation authority')
        now=time.time()
        if not value['issued']<=now<value['expires'] or not 0<value['expires']-value['issued']<=LIFETIME:
            raise ValueError('supervisor task expired/not current')
        producer=value['producer']
        if producer!=process(producer['pid']) or producer['pid'] not in (os.getpid(),os.getppid()):
            raise ValueError('supervisor producer died/restarted or task was not directly delegated')
        context=entry_context()
        source={key:str(val) if isinstance(val,Path) else val for key,val in vars(context).items()}
        if source!=value['source']:raise ValueError('current taskenv/source custody changed')
        path=context.state/'.merge-probe-task.lock'
        lease=json.loads(regular(path))
        if (lease.get('task_sha256')!=digest(raw) or lease.get('descriptor')!=identity(self.descriptor) or
                lease.get('lease')!=identity(self.lease) or lease.get('phase') not in ('issued','executing') or
                lease.get('nonce')!=value['nonce']):
            raise ValueError('copied descriptor or replaced/revoked supervisor lease')
        other=os.open(path,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            if identity(other)!=identity(self.lease):raise ValueError('lease path inode replaced')
            try:fcntl.flock(other,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:pass
            else:raise ValueError('supervisor does not hold the task lease')
        finally:os.close(other)
        observed=observe_source(context)
        if observed!=value['observation']:raise ValueError('task source/head/Owner/host context changed')
        if json.loads(regular(path))!=lease or process(producer['pid'])!=producer or time.time()>=value['expires']:
            raise ValueError('task custody changed during full observation')
        return observed

    def consume(self):
        self.check();raw,value=read_descriptor(self.descriptor)
        path=Path(value['source']['state'])/'.merge-probe-task.lock';row=json.loads(regular(path))
        if row['phase']!='issued':raise ValueError('task already consumed; no repeated probe')
        claim_consumption(path.parent,value['nonce'],digest(raw),value['observation']['binding']['state_identity'])
        row['phase']='executing';lease_write(self.lease,row);self.check()
        return self


@contextmanager
def publish_task():
    """Reviewed host entry produces one bounded turn; no arguments or CLI base."""
    context=entry_context();observed=observe_source(context)
    path=context.state/'.merge-probe-task.lock'
    if path.parent.resolve()!=path.parent.absolute():raise ValueError('task lease parent is not physical')
    statefd=state_directory(context.state,observed['binding']['state_identity'])
    try:lease=os.open(path.name,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600,dir_fd=statefd)
    finally:os.close(statefd)
    descriptor=None;held=False
    try:
        identity(lease);fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB);held=True
        now=time.time()
        value=dict(schema=1,purpose='merge-readonly-probe',nonce=secrets.token_hex(32),
            source={key:str(val) if isinstance(val,Path) else val for key,val in vars(context).items()},
            observation=observed,producer=process(os.getpid()),issued=now,expires=now+LIFETIME)
        raw=encoded(value)
        if len(raw)>16384:raise ValueError('task metadata exceeds the 16 KiB contract')
        descriptor=os.memfd_create('merge-supervisor-task',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
        if os.write(descriptor,raw)!=len(raw):raise ValueError('incomplete supervisor task write')
        fcntl.fcntl(descriptor,fcntl.F_ADD_SEALS,SEALS)
        lease_write(lease,dict(task_sha256=digest(raw),nonce=value['nonce'],descriptor=identity(descriptor),
                              lease=identity(lease),phase='issued'))
        task=Task(descriptor,lease);task.check();yield task
    finally:
        # Descriptors are CLOEXEC and are never added to model/agent pass_fds.
        # Closing the held lock revokes even a copied, still-sealed descriptor.
        try:
            if descriptor is not None:
                lease_write(lease,dict(task_sha256=digest(raw),nonce=value['nonce'],phase='revoked'))
        finally:
            if held:fcntl.flock(lease,fcntl.LOCK_UN)
            if descriptor is not None:os.close(descriptor)
            os.close(lease)
