"""Actual local publisher/run lifetime custody and complete reference drain.

Locality is actual kernel custody and the protected state-bound registry.
Routing host labels never authorize local PID observation. No physical deletion.
The authenticated TaskGO client calls capture in-process before releasing GO.
"""
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import psutil
from . import records as storage
from . import accounting as a
from repair_lifecycle.records import read, digest

SCHEMA = 'task-run-custody/v2'


def route(row,actor):
    """A canonical actor/Task label routes RPC; it never proves locality."""
    host=actor.get('host',row.get('host'))
    if host not in ('khalidWorks','sknana'):raise ValueError('canonical actor routing label required')
    return host


def local_binding(state):
    return dict(boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                uid=os.geteuid(),stateinode=inode(state,directory=True))


def identity(value):
    value = value.get('identity', value)
    result = {k: value[k] for k in ('pid', 'boot', 'created')}
    if (type(result['pid']) is not int or result['pid'] <= 0 or
            not isinstance(result['boot'], str) or not result['boot'] or
            type(result['created']) not in (int,float) or not math.isfinite(result['created']) or result['created'] <= 0):
        raise ValueError('exact run process identity required')
    return result


def process(saved):
    saved = identity(saved); current = psutil.Process(saved['pid'])
    if (saved['boot'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip() or
            saved['created'] != current.create_time() or
            current.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD) or
            current.uids().real != os.geteuid() or current.uids().effective != os.geteuid()):
        raise ValueError('run process identity changed or foreign')
    return current


def inode(path, *, directory=False):
    value = path.lstat()
    if stat.S_ISLNK(value.st_mode) or value.st_uid != os.geteuid() or (
            not stat.S_ISDIR(value.st_mode) if directory else not stat.S_ISREG(value.st_mode)):
        raise ValueError('owned regular run resource required')
    return dict(dev=value.st_dev,ino=value.st_ino)


def qualified(state, run, repo, *, missing=False):
    root = state.parent/'baloot-runs'
    if (repo != run/'repo' or run.parent != root or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}',run.name)):
        raise ValueError('publisher cwd is not an owned run repository')
    inode(root,directory=True)
    try: run_id = inode(run,directory=True)
    except FileNotFoundError:
        if missing:return None
        raise
    inode(repo,directory=True)
    owner = run/'.resource-owner.json'
    raw = read(owner,4096)
    if raw is None or json.loads(raw) != dict(version=1,path=str(run),uid=os.geteuid()):
        raise ValueError('positive run owner marker required')
    return run_id


def lock_path(run):
    directory = run.parent/'.resource-lifetimes';inode(directory,directory=True)
    return directory/(hashlib.sha256(str(run).encode()).hexdigest()+'.lock')


def shared_descriptor(publisher, lock):
    """Inspect the child's kernel READ lock; probe only an independent new FD."""
    expected = inode(lock); found = None
    names = os.listdir(f'/proc/{publisher}/fd')
    if len(names) > 65536: raise ValueError('publisher descriptor census exceeds bound')
    for name in names:
        if not name.isdigit(): raise ValueError('publisher descriptor census malformed')
        try:
            value = os.stat(f'/proc/{publisher}/fd/{name}')
            if (value.st_dev,value.st_ino) != (expected['dev'],expected['ino']):continue
            info = read(Path(f'/proc/{publisher}/fdinfo/{name}'),65536)
        except FileNotFoundError:continue
        if info is None:continue
        for row in info.decode().splitlines():
            match = re.fullmatch(r'lock:\s+\d+: FLOCK\s+ADVISORY\s+READ\s+\d+\s+([0-9a-f]+):([0-9a-f]+):(\d+)\s+0\s+EOF',row)
            if match and (int(match[1],16),int(match[2],16),int(match[3])) == (
                    os.major(expected['dev']),os.minor(expected['dev']),expected['ino']):found=int(name)
    if found is None: raise ValueError('actual publisher lacks inherited kernel shared run custody')
    fd = os.open(lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        if dict(dev=os.fstat(fd).st_dev,ino=os.fstat(fd).st_ino) != expected:
            raise ValueError('run resource lock inode changed')
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return expected,found
        raise ValueError('publisher run shared custody is not effective')
    finally:os.close(fd)  # Never flock/unlock the shared descriptor.


def capture(state,row,actor,publisher,group,*,pr=None):
    state = storage.root(state); host = route(row,actor); local = local_binding(state)
    if os.environ.get('BALOOT2_SHADOW','1') != '0': raise ValueError('shadow run custody refuses reservations')
    actor_id = identity(actor); publisher_id = identity(publisher)
    caller = psutil.Process(); ancestors = {caller.pid,*(p.pid for p in caller.parents())}
    if actor_id['pid'] not in ancestors: raise ValueError('run actor is not the actual client or ancestor')
    process(actor_id); child = process(publisher_id)
    if (child.ppid() != os.getpid() or actor_id['pid'] not in {p.pid for p in child.parents()} or
            type(group) is not int or group != child.pid or os.getpgid(child.pid) != group or os.getsid(child.pid) != group):
        raise ValueError('publisher must be the actual new-session child')
    repo = Path(child.cwd()); run = repo.parent; run_id = qualified(state,run,repo)
    if pr is None and row.get('run') != str(run): raise ValueError('initial publisher run differs from canonical Task')
    if pr is not None and (type(pr) is not int or pr <= 0 or row.get('pr') not in (None,pr)):
        raise ValueError('bound publisher PR differs from canonical Task')
    resource = lock_path(run); resource_id,fd = shared_descriptor(child.pid,resource)
    if (Path(process(publisher_id).cwd()) != repo or os.getpgid(child.pid) != group or
            inode(run,directory=True) != run_id):raise ValueError('publisher run changed during capture')
    value = dict(schema=SCHEMA,scope='local-only',local_kernel=local,host=host,task_code=storage.sid(row['task_code']),generation=row['generation'],
        packet_sha256=storage.packet(row),pr=pr,run=str(run),repo=str(repo),runinode=run_id,
        resource=str(resource),resourceinode=resource_id,resourcefd=fd,
        actoridentity=actor_id,publisheridentity=publisher_id,group=group)
    if not re.fullmatch('[0-9a-f]{32}',value['generation']):raise ValueError('canonical Task generation required')
    if local_binding(state)!=local:raise ValueError('local run registry binding changed during capture')
    value['id'] = digest(value)
    with storage.locked(state):
        path = '.task-close/run-custody/'+value['id']+'.json'; old = a.load(state,path)
        if old is not None and old != value:raise ValueError('run custody immutable identity changed')
        if old is None:a.store(state,path,value)
    return value


def registered(state,value):
    state=storage.root(state)
    if (value.get('schema')!=SCHEMA or value.get('scope')!='local-only' or
            value.get('host') not in ('khalidWorks','sknana')):
        raise ValueError('exact local-only v2 run custody required')
    local=value.get('local_kernel',{})
    if (local.get('uid')!=os.geteuid() or local.get('stateinode')!=inode(state,directory=True) or
            local.get('boot')!=value.get('actoridentity',{}).get('boot') or
            local.get('boot')!=value.get('publisheridentity',{}).get('boot')):
        raise ValueError('run custody does not belong to this actual local state registry')
    record_id = value['id']
    if not re.fullmatch('[0-9a-f]{64}',record_id) or digest({k:v for k,v in value.items() if k!='id'}) != record_id:
        raise ValueError('invalid run custody identity')
    if a.load(state,'.task-close/run-custody/'+record_id+'.json') != value:
        raise ValueError('run custody is not a code-owned local registry entry')
    run,repo = Path(value['run']),Path(value['repo'])
    current = qualified(state,run,repo,missing=True)
    if current is not None and current != value['runinode']:raise ValueError('run directory inode changed')
    if str(lock_path(run)) != value['resource'] or inode(Path(value['resource'])) != value['resourceinode']:
        raise ValueError('run resource lifetime inode changed')
    return value


def publisher_live(saved):
    saved = identity(saved)
    if saved['boot'] != Path('/proc/sys/kernel/random/boot_id').read_text().strip():return False
    try:
        item = psutil.Process(saved['pid'])
        if item.create_time() != saved['created'] or item.status() in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD):return False
        if item.uids().real != os.geteuid() or item.uids().effective != os.geteuid():
            raise ValueError('publisher process ownership is uncertain')
        return True
    except psutil.NoSuchProcess:return False


def drained(state,records,*,idle_actors,current_reader=True,anchors=None):
    """Full local run/reference census; no caller PID is a blanket exemption."""
    runs = {}; blockers = []; registry_ids = []
    try:
        state = storage.root(state)
        anchors=[] if anchors is None else anchors
        if (not isinstance(records,list) or not isinstance(anchors,list) or not records and not anchors or
                len(records)+len(anchors)>10000):raise ValueError('complete run custody records required')
        if type(current_reader) is not bool:raise ValueError('current reader exemption must be boolean')
        known_actors = {}
        for row in anchors:
            from .canonical_run import registered as canonical_run
            value=canonical_run(state,row);registry_ids.append(value['id']);runs[value['run']]=value
            actor=value['actoridentity'];known_actors[digest(actor)]=actor
        for record in records:
            if 'run_custody' in record:
                if record.get('phase') != 'completed':raise ValueError('run publication outcome is not completed')
                record = record['run_custody']
            value = registered(state,record);registry_ids.append(value['id']); previous = runs.get(value['run'])
            if previous is not None and previous['runinode'] != value['runinode']:raise ValueError('run custody ABA')
            runs[value['run']] = value
            actor = value['actoridentity'];known_actors[digest(actor)] = actor
            if publisher_live(value['publisheridentity']):
                blockers.append(dict(pid=value['publisheridentity']['pid'],run=value['run'],kind='registered-publisher-live'))
        ignored = {}
        if not isinstance(idle_actors,list):raise ValueError('typed known idle actor identities required')
        for value in idle_actors:
            actor = identity(value)
            if digest(actor) not in known_actors:raise ValueError('idle actor lacks original registered Task/run custody')
            try:process(actor)
            except psutil.NoSuchProcess:continue
            ignored[actor['pid']] = actor
        if current_reader:
            caller = psutil.Process()
            saved = dict(pid=caller.pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=caller.create_time())
            process(saved);ignored[caller.pid] = saved
        from reap import procs,used_paths,under
        census = procs()
        if (not isinstance(census,list) or len(census)>65536 or
                not any(isinstance(e,tuple) and e and e[0]==os.getpid() for e in census)):
            raise ValueError('complete process census unavailable')
        audit = []
        for entry in census:
            if not isinstance(entry,tuple) or len(entry)!=5:raise ValueError('malformed process census')
            pid,cwd,argv,_,created = entry
            if (type(pid) is not int or pid<=0 or not isinstance(argv,list) or
                    any(not isinstance(v,str) for v in argv) or (cwd is not None and not isinstance(cwd,str)) or
                    type(created) not in (int,float) or not math.isfinite(created)):
                raise ValueError('malformed process reference census')
            if pid in ignored and created == ignored[pid]['created']:
                process(ignored[pid]);continue
            try:refs = used_paths([entry])
            except (OSError,ValueError) as error:
                blockers.append(dict(pid=pid,kind='reference-census-unknown',error=type(error).__name__));continue
            audit.append(dict(pid=pid,created=created,refs=sorted(refs)))
            for run,value in runs.items():
                if any(under(ref,run) or ref.replace(' (deleted)','') == value['resource'] for ref in refs):
                    blockers.append(dict(pid=pid,run=run,kind='unassociated-live-reference'))
        return dict(status='held' if blockers else 'drained',scope='local-only',runs=sorted(runs),blockers=blockers,
                    census_sha256=digest(audit),registry_ids=sorted(set(registry_ids)))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,psutil.Error) as error:
        return dict(status='held',runs=sorted(runs),blockers=blockers,reason=type(error).__name__+': '+str(error))
