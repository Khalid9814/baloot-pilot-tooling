"""Per-PR repair epochs, stops and leases, serialized by the claim mutex."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,json,math,os,re,shutil,stat,sys,tempfile,time,uuid
from contextlib import contextmanager
from pathlib import Path

def save(path,value,*,text=False,durable=False):
    if path.name.startswith('pr-lifecycle-') and len(json.dumps(value).encode())>4*1024*1024:
        raise ValueError('repair lifecycle retention limit reached; preserve history')
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name)
    try:
        with os.fdopen(fd,'w') as stream:
            if text:stream.write(value)
            else:json.dump(value,stream,sort_keys=True)
            stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
        # Owner custody needs directory durability and recoverable errors. Keep
        # the established worker hot-path contract for ordinary lifecycle saves.
        if durable:
            directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(directory)
            finally:os.close(directory)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def ensure_durable_directory(state,path):
    """Create a destination directory and persist it and every ancestor."""
    state=Path(state);path=Path(path)
    try:relative=path.relative_to(state)
    except ValueError as exc:raise ValueError('state install directory escapes state root') from exc
    if relative==Path('.'):return
    if '..' in relative.parts:raise ValueError('invalid state install directory')
    directories=[];current=state
    for part in relative.parts:
        current=current/part
        if current.is_symlink():raise ValueError('symlink state install directory')
        directories.append(current)
    path.mkdir(parents=True,exist_ok=True)
    # Persist both each new directory's contents and the directory entry in its
    # parent. This must happen before a journal can be advanced or removed.
    directories.append(state)
    for directory in reversed(directories):
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)


class InstallRecoveryRefused(RuntimeError):
    """Recovery could not establish a safe committed state generation."""


class StoppedIncident(ValueError):
    """Claim is blocked until an owner disposes the stopped incident."""


@contextmanager
def claim_mutex(state, *, blocking=True):
    """Own the shared claim mutex, recover state installs, then yield."""
    state=Path(state);path=state/'.claimlock.mutex'
    # O_NOFOLLOW rejects symlinks atomically, including replacement races.
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    except OSError as exc:
        raise InstallRecoveryRefused(f'cannot open state claim mutex: {exc}') from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise InstallRecoveryRefused('regular state claim mutex required')
        with os.fdopen(fd,'a') as lock:
            fd=-1
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|(0 if blocking else fcntl.LOCK_NB))
            except BlockingIOError:
                raise
            try:recover_install_set(state)
            except (ValueError,OSError) as exc:
                raise InstallRecoveryRefused(str(exc)) from exc
            yield
    finally:
        if fd>=0:os.close(fd)


@contextmanager
def pr_lifecycle_lock(state,pr,deadline=None):
    """Serialize one PR before any caller enters the shared claim mutex."""
    state = Path(state)
    key = str(pr)
    if not re.fullmatch(r'[1-9][0-9]*', key):
        raise ValueError('invalid lifecycle PR')
    path=state/f'.pr-lifecycle-{key}.mutex'
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError as exc:
        raise ValueError(f'cannot open PR lifecycle lock: {exc}') from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('regular PR lifecycle lock required')
        with os.fdopen(fd,'a') as lock:
            fd=-1
            while True:
                try:
                    flags=fcntl.LOCK_EX|(fcntl.LOCK_NB if deadline is not None else 0)
                    fcntl.flock(lock, flags)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ValueError('publication lifecycle lock busy')
                    time.sleep(min(.05,max(0,deadline-time.monotonic())))
            yield lock
    finally:
        if fd >= 0:
            os.close(fd)


def recover_install_set(state):
    """Recover one validated state generation without replaying over later writes."""
    import hashlib
    state=Path(state); journal=state/'.state-install.json'
    if journal.is_symlink():raise ValueError('symlink state install journal')
    if not journal.exists():
        # Orphan transaction artifacts are safe to discard only under the
        # caller's claim mutex. Destination recovery temps may be nested.
        changed=[]
        for root in state.glob('.state-install-*'):
            if re.fullmatch(r'\.state-install-[0-9a-f]{32}',root.name) and not root.is_symlink() and root.is_dir():
                shutil.rmtree(root);changed.append(state)
        for parent,dirs,names in os.walk(state,followlinks=False):
            dirs[:]=[name for name in dirs if not (Path(parent)/name).is_symlink()]
            for name in names:
                path=Path(parent)/name
                if re.fullmatch(r'\.state-recover-[0-9a-f]{32}',name) and not path.is_symlink() and path.is_file():
                    path.unlink();changed.append(path.parent)
        for directory in sorted(set(changed)):
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        return False
    try:
        row=json.loads(journal.read_bytes())
        if (not isinstance(row,dict) or row.get('version')!=2 or row.get('phase') not in ('prepared','committed') or
            not isinstance(row.get('members'),dict) or not isinstance(row.get('directory'),str) or
            not re.fullmatch(r'\.state-install-[0-9a-f]{32}',row['directory'])):
            raise ValueError('invalid state install journal header')
        members=row['members'];directory=row['directory']
        binding=hashlib.sha256(json.dumps(dict(directory=directory,members=members),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if row.get('binding_sha256')!=binding:raise ValueError('state install journal binding differs')
        from state_generation import selected
        def valid_member(name):
            if not isinstance(name,str) or not name or Path(name).as_posix()!=name:return False
            if selected(name):return True
            if name in ('focus-only.txt','no-light-gate-codes'):return True
            match=re.search(r'([1-9][0-9]*)',name)
            if not match:return False
            from state_generation import authoritative
            return authoritative(name,match[1])
        def valid_stage(stage,digest):
            if digest is None:return stage is None
            return (isinstance(stage,str) and Path(stage).as_posix()==stage and
                Path(stage).parts[0:1]==(directory,) and len(Path(stage).parts)==2 and
                re.fullmatch(r'[0-9]+',Path(stage).parts[1]) is not None)
        for name,member in members.items():
            if not valid_member(name) or not isinstance(member,dict) or set(member)!={'pre_sha256','target_sha256','stage','pre_stage'}:
                raise ValueError('invalid state install member')
            for key in ('pre_sha256','target_sha256'):
                digest=member[key]
                if digest is not None and (not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest)):
                    raise ValueError('invalid state install identity')
            if not valid_stage(member['stage'],member['target_sha256']) or not valid_stage(member['pre_stage'],member['pre_sha256']):
                raise ValueError('invalid state install stage')
        root=state/directory
        if root.is_symlink() or (root.exists() and not root.is_dir()):raise ValueError('invalid state install directory')
        def current_identity(path):
            try:info=path.lstat()
            except FileNotFoundError:return None
            if not stat.S_ISREG(info.st_mode):raise ValueError('nonregular state install member')
            return hashlib.sha256(path.read_bytes()).hexdigest()
        def restore(path,stage,digest):
            if digest is None:
                path.unlink(missing_ok=True);return
            staged=state/stage
            raw=staged.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('state install staged hash differs')
            ensure_durable_directory(state,path.parent)
            tmp=path.parent/('.state-recover-'+uuid.uuid4().hex)
            try:
                os.link(staged,tmp,follow_symlinks=False)
                os.replace(tmp,path)
            finally:tmp.unlink(missing_ok=True)
        plan=[]
        for name,member in sorted(row['members'].items()):
            rel=Path(name)
            path=state/rel
            for parent in (path,*path.parents):
                if parent==state.parent:break
                if parent.is_symlink():raise ValueError('symlink state install member')
            for stage,digest in ((member['stage'],member['target_sha256']),(member['pre_stage'],member['pre_sha256'])):
                if stage is not None:
                    staged=state/stage
                    if staged.is_symlink() or not staged.is_file() or hashlib.sha256(staged.read_bytes()).hexdigest()!=digest:
                        raise ValueError('state install staged hash differs')
            current=current_identity(path)
            pre,target=member['pre_sha256'],member['target_sha256']
            allowed=(pre,target) if row['phase']=='committed' else (target,pre)
            if current not in allowed:
                reason='changed after journal' if row['phase']=='committed' else 'changed during rollback'
                raise ValueError('state install member '+reason)
            plan.append((path,member,current,pre,target))
        # Validate the whole set before the first replacement. A mismatch
        # leaves every destination as it stood when recovery began.
        for path,member,current,pre,target in plan:
            if row['phase']=='committed':
                if current==target:continue
                restore(path,member['stage'],target)
            else:
                # A prepared transaction is rolled back. Atomic replacements
                # leave either the prior complete file or the installed file.
                if current==pre:continue
                restore(path,member['pre_stage'],pre)
        directory=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
        parents={(state/name).parent for name in row['members']}
        for parent in sorted(parents):
            if not parent.exists():continue
            fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        journal.unlink()
        directory=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
        if root.exists():
            shutil.rmtree(root)
            directory=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(directory)
            finally:os.close(directory)
        return True
    except (OSError,KeyError,TypeError,ValueError) as exc:
        raise ValueError('state installation pending recovery; invalid or incomplete recovery: '+str(exc)) from exc

def install_set(state,members):
    """Durably install a mapping of relative names to bytes or None as one set."""
    import hashlib,shutil
    state=Path(state);recover_install_set(state)
    # Replaying the same set is idempotent: identical regular files are already
    # installed, so avoid creating a journal or doing redundant durable writes.
    pending={}
    from state_generation import selected,authoritative
    for name,raw in sorted(members.items()):
        rel=Path(name)
        permitted=selected(name) if isinstance(name,str) else False
        if isinstance(name,str) and not permitted:
            permitted=name in ('focus-only.txt','no-light-gate-codes')
            match=re.search(r'([1-9][0-9]*)',name)
            if match:permitted=permitted or authoritative(name,match[1])
        if not isinstance(name,str) or not name or rel.is_absolute() or '..' in rel.parts or rel.as_posix()!=name or not permitted:
            raise ValueError('invalid state install member')
        path=state/rel
        safe=not path.is_symlink()
        parent=path.parent
        while safe and parent!=state and parent!=parent.parent:
            if parent.is_symlink():safe=False;break
            parent=parent.parent
        if not safe:raise ValueError('unsafe state install destination')
        try:info=path.lstat()
        except FileNotFoundError:prior=None
        else:
            if not stat.S_ISREG(info.st_mode):raise ValueError('nonregular state install destination')
            prior=path.read_bytes()
        if raw is None and prior is None:continue
        elif raw is not None and prior==raw:
            continue
        pending[name]=(raw,prior)
    members=pending
    if not members:return
    directory='.state-install-'+uuid.uuid4().hex; root=state/directory;root.mkdir(mode=0o700)
    rows={}
    try:
        for index,(name,(raw,prior)) in enumerate(sorted(members.items())):
            rel=Path(name)
            target_stage=Path(directory)/str(index) if raw is not None else None
            prior_stage=Path(directory)/str(index+len(members)) if prior is not None else None
            for stage,data in ((target_stage,raw),(prior_stage,prior)):
                if stage is not None:
                    with (state/stage).open('xb') as stream:stream.write(data)
            rows[name]=dict(pre_sha256=hashlib.sha256(prior).hexdigest() if prior is not None else None,
                target_sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,
                stage=target_stage.as_posix() if target_stage is not None else None,
                pre_stage=prior_stage.as_posix() if prior_stage is not None else None)
        from concurrent.futures import ThreadPoolExecutor
        stages=[stage for row in rows.values() for stage in (row['stage'],row['pre_stage']) if stage is not None]
        def flush_stage(stage):
            fd=os.open(state/stage,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(flush_stage,stages))
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        journal=state/'.state-install.json'
        binding=hashlib.sha256(json.dumps(dict(directory=directory,members=rows),sort_keys=True,separators=(',',':')).encode()).hexdigest()
        save(journal,dict(version=2,phase='prepared',directory=directory,members=rows,binding_sha256=binding),durable=True)
        save(journal,dict(version=2,phase='committed',directory=directory,members=rows,binding_sha256=binding),durable=True)
        recover_install_set(state)
    except BaseException:
        # Keep journal and staged generation for restart recovery.
        if not (state/'.state-install.json').exists():shutil.rmtree(root,ignore_errors=True)
        raise
def load(state,pr):
    path=Path(state)/f'pr-lifecycle-{pr}.json'
    if path.is_symlink():raise ValueError('symlink lifecycle')
    from repair_lifecycle.records import read
    raw=read(path)
    row=json.loads(raw) if raw is not None else dict(epoch=0,count=0,signature='',regate='',stopped=False,grant='')
    if not path.exists():
        legacy=Path(state)/f'nochange-count-{pr}'
        if legacy.is_file() and not legacy.is_symlink():row['count']=int(legacy.read_text())
        real=Path(state)/f'nochange-real-{pr}'
        if real.is_file() and not real.is_symlink():row['count']=max(row['count'],int(real.read_text()))
        stops=Path(state).glob(f'ESCALATE-{pr}*')
        row['stopped']=row['count']>=2 or any(p.is_file() and not p.is_symlink() and re.search(r'\bnochange-owner\b',p.read_text()) for p in stops if '.handled-' not in p.name and re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name))
    if not isinstance(row,dict) or type(row.get('count')) is not int or type(row.get('epoch')) is not int or type(row.get('stopped')) is not bool:raise ValueError('invalid lifecycle')
    if row['stopped'] and 'incident_sha256' not in row:
        import hashlib
        incidents=sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(state).glob(f'ESCALATE-{pr}*') if p.is_file() and not p.is_symlink() and '.handled-' not in p.name and re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name) and re.search(r'\bnochange-owner\b',p.read_text()))
        if incidents:row['incident_sha256']=hashlib.sha256('\n'.join(incidents).encode()).hexdigest()
    return row
def verified_continuation_locked(state,pr,row):
    """Resume only a fresh exact, chained PR checkpoint decision; no marker clocks."""
    # A Telegram consumption intent owns the epoch until its outbox binding is durable.
    # Other lifecycle callers must not finish half of that transaction.
    if (Path(state)/f'.owner-consume-{pr}.json').exists():return None
    path=Path(state)/f'owner-continue-{pr}'
    if not path.is_file() or path.is_symlink():return None
    try:
        from owner_continuation import verify_grant
        from repair_lifecycle.rounds import current as repair_count
        from repair_lifecycle.checkpoints import question_checkpoint
        from repair_lifecycle.api import read_limit
        current=repair_count(state,pr,row)
        limit=read_limit(state)
        identity,ceiling=verify_grant(state,pr,current,limit,row.get('incident_sha256',''))
        grant=json.loads(path.read_text());checkpoint=grant['checkpoint']
        if identity==row['grant']:return row
        if checkpoint!=question_checkpoint(state,pr,row):return None
        return apply_locked(state,pr,'continue',grant=identity)
    except (OSError,ValueError,KeyError,TypeError):return None
def new_stop_incident(row):
    incident=row.pop('incident_sha256',None)
    if incident:
        row.setdefault('incident_history',[]).append(dict(epoch=max(0,row['epoch']-1),incident_sha256=incident))
def continuation_target(row,grant):
    target=dict(row,epoch=row['epoch']+1,count=0,signature='',regate='',stopped=False,grant=grant)
    if row.get('checkpoint'):target['grant_checkpoint']=row['checkpoint']
    return target
def apply_locked(state,pr,op,**args):
    state=Path(state)
    # This function is the shared boundary for every lifecycle and claim
    # mutation. Its caller already owns .claimlock.mutex; recovery deliberately
    # takes no lock of its own. Refuse the operation if recovery cannot finish.
    recover_install_set(state)
    row=load(state,pr);was_stopped=row['stopped']
    intent=state/f'.owner-consume-{pr}.json'
    durable=intent.exists()
    if intent.exists() or intent.is_symlink():
        if intent.is_symlink():raise ValueError('symlink consumption intent')
        pending=json.loads(intent.read_bytes())
        if op not in ('state','continue') or (op=='continue' and args.get('grant')!=pending['identity']):
            raise ValueError('owner continuation consumption pending')
    if args.get('persist_migration',True) and row['stopped'] and not (state/f'pr-lifecycle-{pr}.json').exists():save(state/f'pr-lifecycle-{pr}.json',row)
    lease=args.get('lease')
    if lease is not None:
        directory=state/f'claimlock-{pr}'
        if ((directory/'holder').read_text().strip()!=f"{lease['host']} {lease['pid']}" or
            (directory/'generation').read_text().strip()!=lease['generation']):raise ValueError('stale central repair lease')
    from repair_lifecycle.api import OPS, dispatch, request
    if op in OPS:
        row,result=dispatch(state,pr,row,op,request(args.get('signature','')),lease,
                            head_observation=args.get('_head_observation'))
        if op!='round-view':
            save(state/f'pr-lifecycle-{pr}.json',row,durable=True)
        if 'checkpoint' in result:
            from repair_lifecycle.checkpoints import materialize
            materialize(state,pr,row)
        if 'rounds' in row and op!='round-view':
            from repair_lifecycle.rounds import count as repair_count
            save(state/f'fixcount-{pr}',str(repair_count(row))+'\n',text=True,durable=True)
        if result.get('blocked'):raise ValueError(result['blocked'])
        return dict(row,round_receipt=result)
    if op=='check':
        if lease is not None and 'rounds' in row:
            from repair_lifecycle.records import repair_protocol
            repair_protocol(state,pr,lease)
        if lease is not None:
            from repair_lifecycle.records import read
            if read(state/f'claimlock-{pr}'/'purpose',128,missing=b'repair\n')!=b'repair\n':
                raise ValueError('maintenance claim cannot publish or run a repair')
        from repair_lifecycle.checkpoints import supersede_open_policy
        if supersede_open_policy(state,pr,row):
            save(state/f'pr-lifecycle-{pr}.json',row,durable=True)
        if row['stopped'] or row['grant']:
            resumed=verified_continuation_locked(state,pr,row)
            if resumed is not None:row=resumed
            elif row['grant']:
                row['stopped']=True
                if not was_stopped and not row.get('checkpoint'):new_stop_incident(row)
                save(state/f'pr-lifecycle-{pr}.json',row)
        if row['stopped']:
            raise StoppedIncident('owner disposition required for this no-change repair epoch')
    elif op=='signature':row['signature']=args.get('signature','')
    elif op=='nochange':
        if 'rounds' in row:
            from repair_lifecycle.rounds import active
            from repair_lifecycle.records import lease_identity
            attempt=active(row,lease_identity(state,pr,lease))
            if attempt is None or not attempt['steps']:raise ValueError('no substantive writer attempt to record')
            observed=row.setdefault('nochange_attempts',[])
            if attempt['id'] in observed:return row
            observed.append(attempt['id'])
        row['count']+=1;row['signature']=args.get('signature','');row['stopped']|=row['count']>=2
        if row['stopped'] and 'rounds' in row:
            from repair_lifecycle.checkpoints import stop
            stop(state,pr,row,'nochange',row['signature'])
    elif op=='regate':
        sig=args.get('signature','')
        if not sig:raise ValueError('regate signature required')
        if row['regate']==sig:row['stopped']=True
        row['regate']=sig
    elif op=='stop':row['stopped']=True
    elif op=='continue':
        grant=args.get('grant','')
        if len(grant)!=64 or any(c not in '0123456789abcdef' for c in grant):raise ValueError('verified owner grant digest required')
        if grant!=row['grant']:
            if durable:
                if row not in (pending['old'],pending['target']):raise ValueError('owner consumption row changed')
                row=dict(pending['target'])
            else:row=continuation_target(row,grant)
    elif op!='state':raise ValueError('invalid lifecycle operation')
    if op not in ('check','state'):
        if row['stopped'] and not was_stopped and not row.get('checkpoint'):
            # Keep the consumed incident through release; a new stop gets a new identity.
            new_stop_incident(row)
        save(state/f'pr-lifecycle-{pr}.json',row,durable=durable or bool(row.get('checkpoint')))
        if row.get('checkpoint'):
            from repair_lifecycle.checkpoints import materialize
            materialize(state,pr,row)
        # Derived compatibility view, written only by the authoritative transaction.
        if op in ('nochange','continue'):
            save(state/f'nochange-count-{pr}',str(row['count'])+'\n',text=True,durable=durable)
    return row
def release_path(state,pr):
    return Path(state)/f'.owner-release-{pr}.json'

def release_record(state,pr):
    path=release_path(state,pr)
    if path.is_symlink():raise ValueError('symlink owner release')
    if not path.exists():return None
    row=json.loads(path.read_bytes())
    if not isinstance(row,dict) or row.get('phase') not in ('prepared','mutating','verified','completed','unrelated'):
        raise ValueError('invalid owner release phase')
    return row

def scope_blocker(raw,pr,paths):
    """Only the producer's exact path-only scope gap is covered by this decision."""
    try:text=raw.decode()
    except UnicodeError:return False
    match=re.fullmatch(str(pr)+r' SCOPE_UPDATE_REQUIRED ([^\r]+)\n?',text)
    # The producer emits one literal path per line. Splitting whitespace could
    # mistake an unapproved filename containing spaces for two approved files.
    needed=match[1].splitlines() if match else []
    return bool(needed and all(path in paths for path in needed))

def release_incident(state,pr,binding):
    import hashlib
    state=Path(state);path=state/f'ESCALATE-{pr}'
    if path.is_symlink() or not path.is_file():return False
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=binding['escalation_sha256']:return False
    # A second open incident is not disposed by this operation either.
    if any(p.exists() or p.is_symlink() for p in state.glob(f'ESCALATE-{pr}-*')):return False
    return binding['operation']!='scope' or scope_blocker(raw,pr,binding['paths'])

def save_release(state,pr,record):
    save(release_path(state,pr),record,durable=True)

def finish_release_locked(state,pr,record):
    """Only a verified external release may retire the exact original incident."""
    import hashlib
    if record['phase'] not in ('verified','completed','unrelated'):raise ValueError('release is not verified')
    state=Path(state)
    record['disposition_custody']=1
    if not record.get('release_generation'):
        import sys
        sys.path.insert(0,str(state.parent/'sup'))
        from code_generation import source_generation
        record['release_generation']=source_generation(state.parent.parent)['generation']
    handled=state/record['handled'];incident=state/f'ESCALATE-{pr}'
    if not re.fullmatch(r'ESCALATE-'+str(pr)+r'\.handled-telegram-(?:[0-9]+|ledger-[0-9]+)',record['handled']):
        raise ValueError('invalid handled destination')
    if handled.is_symlink():raise ValueError('symlink handled destination')
    if record['phase']=='unrelated':
        save_release(state,pr,record)
        try:from disposition.store import write_disposition
        except ModuleNotFoundError:from sup.disposition.store import write_disposition
        write_disposition(state,pr,record)
        return
    if handled.exists():
        if hashlib.sha256(handled.read_bytes()).hexdigest()!=record['escalation_sha256']:
            raise ValueError('handled incident differs')
    elif release_incident(state,pr,record):
        incident.rename(handled)
        directory=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
    else:raise ValueError('release incident changed')
    record['phase']='completed';save_release(state,pr,record)
    try:from disposition.store import write_disposition
    except ModuleNotFoundError:from sup.disposition.store import write_disposition
    write_disposition(state,pr,record)

def transact(state,pr,op,**args):
    state=Path(state)
    args.pop('_head_observation',None)  # No caller-provided observation crosses the RPC boundary.
    if op=='round-regated':
        from repair_lifecycle.regate import observe
        args['_head_observation']=observe(pr)  # Network is outside the shared claim mutex.
    with pr_lifecycle_lock(state,pr):
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return apply_locked(state, pr, op, **args)
def remote_dead(snapshot,saved,now=None):
    now=time.time() if now is None else now
    try:
        stamp=snapshot['generated'];processes=snapshot['processes']
        # Validate the ENTIRE census and saved identity before drawing any
        # absence, replacement, or reboot conclusion. Malformed is uncertain.
        if not isinstance(saved,dict) or type(saved.get('pid')) is not int or saved['pid']<=0:return False
        if not isinstance(saved.get('boot'),str) or not saved['boot']:return False
        for key in ('created','observed'):
            value=saved.get(key)
            if type(value) not in (int,float) or not math.isfinite(value) or value<=0:return False
        if snapshot.get('complete') is not True or type(stamp) not in (int,float) or not math.isfinite(stamp) or not now-90<=stamp<=now or stamp<=saved['observed']:return False
        if not isinstance(snapshot.get('boot'),str) or not snapshot['boot'] or not isinstance(processes,dict):return False
        if any(not isinstance(pid,str) or not re.fullmatch(r'[1-9][0-9]*',pid) or type(created) not in (int,float) or not math.isfinite(created) or created<=0 for pid,created in processes.items()):return False
        if snapshot['boot']!=saved['boot']:return True
        key=str(saved['pid'])
        if key not in processes:return True
        return processes[key]!=saved['created']
    except (KeyError,TypeError,ValueError):return False
def publication_retired(state,pr):
    path=Path(state)/f'publication-{pr}.json'
    if not path.exists():return True
    try:
        if path.is_symlink():return False
        from repair_lifecycle.records import read
        record = json.loads(read(path, 1024 * 1024, missing=None).decode('utf-8'))
        saved = record['identity']
        if record['host']=='sknana':
            snapshot=json.loads(read(Path(state)/'sknana-working.json',1024 * 1024,missing=None).decode('utf-8'))
            return remote_dead(snapshot,saved)
        if record['host']!='khalidWorks':return False
        import psutil
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        try:created=psutil.Process(saved['pid']).create_time()
        except psutil.NoSuchProcess:return True
        return boot!=saved['boot'] or created!=saved['created']
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False
if __name__=='__main__':
    try:
        if sys.argv[1:2] in (['--create'],['--resume-create']):
            from repair_lifecycle.creation import create
            raw=sys.stdin.buffer.read(256*1024+1)
            if len(raw)>256*1024:raise ValueError('bounded creation request required')
            print(create(sys.argv[2],json.loads(raw),existing_pr=int(sys.argv[3]) if sys.argv[1]=='--resume-create' else None)['url']);sys.exit(0)
        if sys.argv[1:2]==['--repair-ready']:
            from repair_lifecycle.creation import ready
            if not ready(sys.argv[2],int(sys.argv[3])):raise ValueError('repair accounting requires exact creation receipt or reviewed legacy adoption')
            sys.exit(0)
        if sys.argv[1:2]==['--maintenance']:
            from repair_lifecycle.maintenance import perform
            _,state,pr,kind,proof,digest=sys.argv[1:]
            print(json.dumps(perform(state,int(pr),kind,proof,digest)));sys.exit(0)
        state,pr,op,*rest=sys.argv[1:];kwargs={}
        if rest:kwargs['signature']=rest[0]
        if len(rest)>=4:kwargs['lease']=dict(host=rest[1],pid=int(rest[2]),generation=rest[3])
        print(json.dumps(transact(state,int(pr),op,**kwargs)))
    except (OSError,ValueError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
