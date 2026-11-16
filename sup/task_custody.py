"""Canonical task identity custody survives pre-branch crashes on either host."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,json,os,re,time,uuid,sys,base64
from pathlib import Path
from claim_identity import dead
from pr_lifecycle import save

def code(text):
    values=re.findall(r'^TASK_CODE: *([A-Za-z0-9][A-Za-z0-9._-]*) *$',text,re.M)
    if len(values)!=1:raise ValueError('one canonical task code required')
    return values[0]
def reserve(state,text,host,pid,identity=None):
    return _reserve(state,text,host,pid,identity)

def reserve_task(state,text,host,pid,identity=None):
    if os.environ.get('BALOOT2_SHADOW','1')!='0':raise ValueError('shadow Task reservation refuses writes')
    if host!='khalidWorks':raise ValueError('authenticated worker reservation source observation required')
    from task_close import producer_binding
    if identity is None:
        import psutil
        identity=dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time())
    if not isinstance(identity,dict) or identity.get('pid')!=pid:
        raise ValueError('reservation actor differs from requested controller')
    observed=producer_binding.capture(identity)
    from task_close.source_profiles import capture
    profile=capture(state)
    if profile['digest']!=observed['source_profile_digest']:raise ValueError('reservation producer source changed')
    return _reserve(state,text,host,pid,identity,source_profile=profile,producer_observation=observed)

def _reserve(state,text,host,pid,identity=None,*,source_profile=None,producer_observation=None):
    state=Path(state);sid=code(text)
    if source_profile is not None:
        from task_close import records
        state=records.root(state);sid=records.sid(sid);root=records.member(state,'task-leases')
    else:root=state/'task-leases'
    root.mkdir(exist_ok=True)
    from task_close.custody import admission_info
    locks=admission_info(state,sid,text)  # chooser validation precedes claim mutex; never nest them
    guard=records.locked(state) if source_profile is not None else (state/'.claimlock.mutex').open('a')
    with guard as lock:
        if source_profile is None:fcntl.flock(lock,fcntl.LOCK_EX)
        else:
            from task_close.producer_binding import recheck
            recheck(producer_observation)
            from task_close.source_profiles import load as load_profile
            profile=load_profile(state,dict(source_profile_ref=source_profile))
            observed_actor=producer_observation['actor']
            if (host!='khalidWorks' or pid!=observed_actor['pid'] or not isinstance(identity,dict) or
                    any(identity.get(key)!=observed_actor[key] for key in ('pid','boot','created')) or
                    profile['digest']!=producer_observation['source_profile_digest']):
                raise ValueError('canonical reserve differs from actual source controller observation')
        path=records.member(state,'task-leases/'+sid+'.json') if source_profile is not None else root/(sid+'.json')
        old=records.load(path) if source_profile is not None else (json.loads(path.read_text()) if path.exists() else None)
        if old is not None:
            if source_profile is None and old.get('effect_protocol'):
                raise ValueError('old Task helper cannot downgrade a Task GO generation')
            if source_profile is not None and not old.get('source_profile_ref'):
                raise ValueError('legacy Task requires explicit reviewed reconciliation before new producer admission')
            if old.get('phase')=='terminal-held':
                from task_terminal import problem
                if problem(state,text.encode()) is None:old['phase']='released';save(path,old)
        if old is not None and (old.get('phase') not in ('released','recovered') or old.get('terminal')=='merged'):raise ValueError('task already has custody or bound PR')
        if identity is None:
            import psutil
            identity=dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time(),observed=time.time())
        row=dict(task_code=sid,packet=text,host=host,identity=identity,generation=uuid.uuid4().hex,phase='reserved',
                 branch='codex/'+sid.lower(),pr=None,
                 lock_rows=locks['rows'],lock_directory=locks['directory'])
        if source_profile is not None:
            row.update(effect_protocol='task-publication-v1',source_profile_ref=source_profile,
                       producer_binding=producer_observation,producer_binding_sha256=records.digest(producer_observation))
        packet_path=root/(sid+'.md')
        if source_profile is None:
            save(path,row);packet_path.write_text(text);return row
        # A new producer never overwrites an unregistered packet projection.
        # Its actual immutable full stamp is retained before any GO is possible.
        from task_close import records
        from task_close.local_projection_receipts import capture_packet
        packet_path=records.member(state,'task-leases/'+sid+'.md')
        if packet_path.exists():raise ValueError('unowned packet projection requires reconciliation')
        fd=os.open(packet_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(text.encode());stream.flush();os.fsync(stream.fileno())
        directory=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
        # Publish the canonical generation before capture_packet checks it on
        # disk. No effect can proceed until the second write seals its stamp;
        # a crash in between leaves a reserved, fail-closed Task for recovery.
        records.save(path,row)
        row['packet_projection']=capture_packet(state,row)
        records.save(path,row)
        return row

def update(state,sid,generation,holder=None,**fields):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);path=state/'task-leases'/(sid+'.json');row=json.loads(path.read_text())
        from repair_lifecycle.creation_recovery import require_holder
        row=require_holder(state,sid,holder)
        from task_close.custody import mutable,validate_update
        row=mutable(state,sid,generation,holder)
        validate_update(row,fields)
        if 'run' in fields and row.get('effect_protocol'):
            from task_close import canonical_run
            anchor=canonical_run.capture(state,row,fields['run'])
            row=dict(row,canonical_run_anchor=anchor['id'])
        if fields.get('phase')=='terminal-held':
            from task_terminal import hold
            hold(state,row['packet'].encode(),'terminal-task-incident',fields['incident'])
        if fields.get('phase')=='released' and row.get('effect_protocol'):
            from task_close.local_projection_receipts import retire_packet
            retire_packet(state,row)
        row.update(fields);save(path,row)
        if row['phase']=='released' and not row.get('effect_protocol'):path.with_suffix('.md').unlink(missing_ok=True)
        return row


def seed_slot_projection(state,sid,generation,slot,holder):
    """Create a new immutable slot snapshot, or verify the current generation."""
    from task_close import records
    from task_close.local_projection_receipts import read
    if type(slot) is not int or slot<=0:raise ValueError('positive Task slot required')
    row=records.current(state,sid,generation)
    if row.get('effect_protocol')!='task-publication-v1':
        raise ValueError('Task publication capability required for slot projection')
    records.mutable(state,sid,generation,holder)
    path=records.member(state,'task-lease-slot'+str(slot)+'.json')
    raw,_=read(state,path.name)
    if raw is None:
        records.save(path,row)
        return row
    previous=json.loads(raw)
    if (not isinstance(previous,dict) or any(previous.get(key)!=row.get(key) for key in
            ('task_code','generation','host','identity','packet'))):
        raise ValueError('existing slot projection belongs to another Task generation')
    return previous

def reconcile(state,sid,effects):
    """effects returns False only after complete authoritative branch/PR census."""
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);path=state/'task-leases'/(sid+'.json');row=json.loads(path.read_text())
        if row['phase'] in ('released','recovered','terminal-held','closing') or row.get('terminal_event') or not dead(state,row['host'],row['identity']):return False
    # Remote census is observation, never custody of the global claim mutex.
    terminal=terminal_pr(row) if row.get('pr') else None
    if terminal:
        from task_close.engine import close_pr
        outcome=close_pr(state,row['pr'],Path(row.get('run',''))/'repo')
        return outcome.get('status')=='closed'
    effect=effects(row)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=json.loads(path.read_text())
        from task_close.records import current as task_current
        if current!=row or not dead(state,row['host'],row['identity']):return False
        task_current(state,sid,row['generation'])
        if effect is not False:
            row['phase']='recovery-required';save(path,row);return False
        if row.get('effect_protocol'):
            from task_close.publishers import drain_unbound
            drain_unbound(state,row)
        queue=state/'priority-queue';queue.mkdir(exist_ok=True);dest=queue/('00-recovered-'+sid+'.md')
        if dest.exists() and dest.read_text()!=row['packet']:raise ValueError('recovery queue conflict')
        dest.write_text(row['packet'])
        if row.get('effect_protocol'):
            from task_close.local_projection_receipts import retire_packet
            retire_packet(state,row)
        else:path.with_suffix('.md').unlink(missing_ok=True)
        row['phase']='recovered';save(path,row);return True

def terminal_pr(row):
    import subprocess
    try:
        response=subprocess.run(['gh','api','repos/Khalid9814/baloot-platform/pulls/'+str(row['pr'])],capture_output=True,text=True,timeout=30)
        if response.returncode:return None
        pr=json.loads(response.stdout)
        if pr.get('number')==row['pr'] and pr.get('head',{}).get('ref')==row['branch'] and pr.get('state')=='closed':return 'merged' if pr.get('merged_at') else 'closed'
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):pass
    return None

def observed_effects(row):
    """False requires complete PR pagination plus definitive missing branch."""
    import subprocess
    try:
        response=subprocess.run(['gh','api','repos/Khalid9814/baloot-platform/pulls?state=all&per_page=100','--paginate','--slurp'],capture_output=True,text=True,timeout=60)
        if response.returncode:return None
        pages=json.loads(response.stdout)
        if not isinstance(pages,list) or not pages or any(not isinstance(p,list) for p in pages):return None
        prs=[pr for page in pages for pr in page]
        if any(not isinstance(pr,dict) for pr in prs):return None
        matching=[pr for pr in prs if '('+row['task_code']+')' in pr.get('title','') or pr.get('head',{}).get('ref')==row['branch']]
        if matching:return True
        response=subprocess.run(['gh','api','-i','repos/Khalid9814/baloot-platform/git/ref/heads/'+row['branch']],capture_output=True,text=True,timeout=30)
        if response.returncode==0:return True
        # HTTP status, never a prose substring, establishes absence.
        if re.search(r'^HTTP/\S+ 404(?: |$)',response.stdout,re.M):return False
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):pass
    return None

def reconcile_all(state):
    for path in (Path(state)/'task-leases').glob('*.json'):
        try:reconcile(state,path.stem,observed_effects)
        except (OSError,ValueError,KeyError,TypeError):continue

def protects(state,run):
    for path in (Path(state)/'initial-publications').glob('*.json'):
        try:
            job=json.loads(path.read_text())
            if job['status']!='bound' and job['values']['W']==str(run):return True
        except (OSError,ValueError,KeyError,TypeError):return True
    for path in (Path(state)/'task-leases').glob('*.json'):
        try:
            row=json.loads(path.read_text())
            if row.get('phase') not in ('released','recovered','bound') and row.get('run')==str(run):return True
        except (OSError,ValueError):return True
    return False


# Initial implementations retain their original run and task custody until bound.
INITIAL_FIELDS = ('W', 'SLOT', 'PLAN_NEXT', 'TASK_BASE_BRANCH', 'TASK_WORK_BRANCH',
                  'TASK_LEASE_RECORD', 'TASK_START_HEAD', 'LA_SHA', 'LA_TC', 'LA_AT',
                  'LA_EPOCH', 'LA_ARCH', 'LA_HEAD', 'LA_REL', 'LA_NOTE',
                  'PRIO_FILE', 'PRIO_TAKEN', 'PRIO_LABEL')

def initial_alert(state, path, row, reason):
    """One durable, task-specific diagnostic; never a global recovery stop."""
    save(Path(state)/('ESCALATE-initial-'+path.stem+'.json'),
         dict(task_code=row.get('task_code',path.stem),job=str(path),
              status=row.get('status','terminal-held'),reason=reason,
              attempt=row.get('attempt',0),next_attempt_at=row.get('next_attempt_at'),
              run=row.get('values',{}).get('W'),observed=time.time()))

def initial_hold(state, path, row, reason):
    row.update(status='terminal-held',last_error=reason)
    save(path,row);initial_alert(state,path,row,reason)

def initial_jobs(state, slot, sid=None, *, locked=False):
    """Quarantine invalid records in place, retaining the original bytes/run."""
    for path in sorted((Path(state)/'initial-publications').glob('*.json')):
        if sid is not None and path.stem!=sid:continue
        raw=None
        from repair_lifecycle.records import read
        task_raw=read(Path(state)/'task-leases'/(path.stem+'.json'))
        try:
            if path.is_symlink() or not path.is_file():raise ValueError('job must be a regular non-symlink file')
            raw=path.read_bytes();row=json.loads(raw)
            if not isinstance(row,dict):raise ValueError('job must be an object')
            from task_close.records import current as task_current
            task_current(state,path.stem,row['generation'])
            if row.get('status') in ('bound','terminal-held','terminal-closed'):continue
            values=row['values']
            if row['status']!='pending':raise ValueError('unknown job status')
            if any(not isinstance(values[k],str) for k in INITIAL_FIELDS):
                raise ValueError('initial values must be strings')
            if code('TASK_CODE: '+row['task_code'])!=path.stem or values['PLAN_NEXT']!=row['task_code']:
                raise ValueError('job task identity differs')
            if values['LA_SHA'] and (not values['LA_EPOCH'].isdigit() or int(values['LA_EPOCH'])<=0):
                raise ValueError('missing valid admission archive epoch')
            if values['LA_SHA'] and any(not values[k] for k in ('LA_TC','LA_AT','LA_ARCH','LA_HEAD','LA_REL')):
                raise ValueError('missing durable admission context')
            if type(row.get('attempt',0)) is not int or not 0<=row.get('attempt',0)<=3:
                raise ValueError('invalid initial attempt count')
            if row.get('attempt',0):
                last=row['last_attempt'];due=row.get('next_attempt_at',last+60*row['attempt'])
                if (type(last) not in (int,float) or type(due) not in (int,float)
                        or not 0<last<=due<float('inf') or due<last+60*row['attempt']):
                    raise ValueError('invalid initial retry clock')
            if slot is not None and values['SLOT']!=str(slot):continue
            if row.get('attempt',0)>=3:
                scan_hold(state,path,row,'initial publication retry budget exhausted',raw,task_raw,locked=locked);continue
            if time.time()<row.get('next_attempt_at',row.get('last_attempt',0)+60*row.get('attempt',0)):
                continue
            yield path,row
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError) as error:
            # Preserve even malformed bytes inside the held envelope. Cleanup
            # conservatively protects unknown runs rather than losing work.
            held=dict(status='terminal-held',quarantined=base64.b64encode(raw).decode() if raw is not None else None,encoding='base64')
            reason='invalid initial publication record: '+str(error)+'; run cleanup is disabled by this corrupt job until owner repair/removal'
            if raw is None:initial_alert(state,path,held,reason)
            else:scan_hold(state,path,held,reason,raw,task_raw,locked=locked)

def scan_hold(state,path,row,reason,raw,task_raw,*,locked=False):
    return scan_mutate(state,path,raw,task_raw,lambda:initial_hold(state,path,row,reason),locked=locked)

def scan_mutate(state,path,raw,task_raw,action,*,locked=False):
    """Scans cannot overwrite a job or Task that changed since observation."""
    from contextlib import nullcontext
    from repair_lifecycle.creation import locked as claim_lock
    from repair_lifecycle.records import read
    with nullcontext() if locked else claim_lock(state):
        if read(path)!=raw or read(Path(state)/'task-leases'/(path.stem+'.json'))!=task_raw:return False
        from task_close.records import current
        try:current(state,path.stem)
        except ValueError:return False
        action();return True


def initial_attempt(path, row):
    row.update(attempt=row.get('attempt',0)+1,last_attempt=time.time())
    row['next_attempt_at']=row['last_attempt']+60*row['attempt']
    save(path,row)

def initial_start(state, sid, holder=None):
    from repair_lifecycle.creation import locked
    from repair_lifecycle.creation_recovery import require_holder
    with locked(state):
        require_holder(state,sid,holder)
        if holder is None:raise ValueError('current Task holder context required')
        from task_close.records import mutable
        mutable(state,sid,holder['generation'],holder)
        for path,row in initial_jobs(state,None,sid,locked=True):
            initial_attempt(path,row);return
        raise ValueError('initial publication held or in retry backoff')

def initial_result(state, sid, rc, stage, holder=None):
    from repair_lifecycle.creation import locked
    from repair_lifecycle.creation_recovery import require_holder
    with locked(state):
        require_holder(state,sid,holder)
        if holder is None:raise ValueError('current Task holder context required')
        from task_close.records import mutable
        mutable(state,sid,holder['generation'],holder)
        return _initial_result(state,sid,rc,stage)

def _initial_result(state,sid,rc,stage):
    path=Path(state)/'initial-publications'/(sid+'.json');row=json.loads(path.read_text())
    if row['status']=='bound':return int(rc)
    if row['status']=='terminal-held':return int(rc) or 1
    reason='initial publication incomplete at '+stage+' (rc='+str(rc)+')'
    row.update(last_error=reason,next_attempt_at=time.time()+60*row['attempt'])
    if row['attempt']>=3:initial_hold(state,path,row,reason+'; retry budget exhausted')
    else:save(path,row);initial_alert(state,path,row,reason)
    return int(rc) or 1

def initial_save(state,values):
    from task_close.records import locked
    with locked(state):return _initial_save(state,values)

def _initial_save(state, values):
    import hashlib, subprocess
    state=Path(state); lease=json.loads(values['TASK_LEASE_RECORD']);sid=lease['task_code']
    from task_close.records import mutable
    actual=mutable(state,sid,lease['generation'])
    from task_close.records import context
    if context(actual)!=context(lease) or actual['packet']!=lease['packet']:
        raise ValueError('initial publication serialized task differs')
    lease=actual
    run=Path(values['W']);packet=run/'repo/.autopilot/task-packet.md'
    if code(packet.read_text())!=sid or packet.read_text()!=lease['packet']:
        raise ValueError('initial publication packet differs from custody')
    root=state/'initial-publications';root.mkdir(exist_ok=True)
    path=root/(sid+'.json')
    if path.exists():
        old=json.loads(path.read_text())
        if old['generation']!=lease['generation'] or old['values']['W']!=str(run):
            raise ValueError('initial publication already has custody')
        return path
    save(path,dict(task_code=sid,generation=lease['generation'],status='pending',attempt=0,
                   packet_sha256=hashlib.sha256(packet.read_bytes()).hexdigest(),
                   head=subprocess.check_output(['git','-C',str(run/'repo'),'rev-parse','HEAD'],text=True,timeout=5).strip(),values=values))
    return path

def initial_authority(state, repo, row):
    """Replay current authority before any recovery writer or publication."""
    from plan_evidence import Provider, TASKS
    from plan_overlays import load_effective, bind_sources
    from plan_completion import Completion
    from plan_agreement import check
    from agreement_producer import headers
    from integration_scope import stage
    from repair_lifecycle.creation_recovery import inherited_run_fds
    import agreement_producer as ap
    tasks=Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))
    plan=load_effective(tasks/'master-plan.json',state,repo,tasks/'plan-completions.tsv')
    if ap.chooser().executable_problems(plan, str(tasks/'plan-enforcement-receipt.md')):
        raise ValueError('plan no longer executable')
    provider=Provider(plan,state,repo)
    bind_sources(provider,tasks/'master-plan.json',tasks/'plan-completions.tsv')
    sid=row['task_code'];s=next(s for s in plan['slices'] if s['slice_id']==sid)
    if s.get('kind')!='PR' or s.get('status') not in ('TODO','QUEUED'):
        raise ValueError('initial publication slice no longer executable')
    records=ap.chooser().load_records(tasks/'plan-completions.tsv',set(x['slice_id'] for x in plan['slices']))
    engine=Completion(plan,records,provider)
    problem=engine.admission_problem(s,new_admission=False,started={sid})
    if problem or engine.done(sid) or not all(engine.dependency(d) for d in engine.dependencies(s)):
        raise ValueError(problem or 'initial publication dependencies/completion changed')
    packet=Path(repo)/'.autopilot/task-packet.md';base=headers(packet.read_text())['MEASURED_BASE'].strip()
    check(provider,s,packet,base)
    from nochange_preflight import packet_paths
    paths=packet_paths(packet.read_text())
    from integration_scope import git
    changed=set(filter(None,git(repo,'diff','--name-only','-z','origin/main...HEAD',resource_fds=inherited_run_fds()).decode().split('\0')))
    if changed-set(paths):raise ValueError('retained initial commits exceed agreed scope')
    stage(repo,paths,resource_fds=inherited_run_fds())
    # Retained reservations cannot be replaced by another slice during recovery.
    from plan_locks import Locks
    open_prs=[dict(number=p['number'],files=[f['filename'] for f in provider.api('pulls/'+str(p['number'])+'/files',pages=True)])
              for p in provider.open_prs if p['head']['ref']!=row['values']['TASK_WORK_BRANCH']]
    locks=Locks(tasks/'locks',time.time(),open_prs,lambda pr:'OPEN',lambda sid:True,state=state)
    with locks.transaction():
        held={r['path']:r for _,r in locks.records()}
        from task_close.records import current
        lease=current(state,sid,row['generation'])
        captured={value['path']:value for value in lease.get('lock_rows',[])}
        if set(captured)!=set(s.get('lock_files',[])) or any(held.get(p)!=value for p,value in captured.items()):
            raise ValueError('initial publication exact lock reservation changed')

def initial_next(state, slot, authority=initial_authority, *, recovery_pid=None,task_protocol=True):
    import hashlib, shlex, subprocess
    from plan_errors import Fatal
    from repair_lifecycle.creation_recovery import admission, Busy, inherited_run_fds
    from contextlib import nullcontext
    state=Path(state)
    for path,row in initial_jobs(state,slot):
        from repair_lifecycle.records import read
        raw=read(path);task_raw=read(state/'task-leases'/(row['task_code']+'.json'))
        if not task_protocol and json.loads(task_raw).get('effect_protocol'):
            initial_alert(state,path,row,'old recovery entry cannot resume Task GO generation');continue
        try:
            from repair_lifecycle.creation import locked
            from repair_lifecycle.creation_recovery import settle
            with locked(state):
                settle(state,row['task_code'])
                raw=path.read_bytes();row=json.loads(raw)
                task_raw=(state/'task-leases'/(row['task_code']+'.json')).read_bytes()
            values=row['values'];run=Path(values['W']);repo=run/'repo'
            if run.is_symlink() or repo.is_symlink() or run.parent.resolve()!=(state.parent/'baloot-runs').resolve():
                raise ValueError('unsafe initial publication run')
            lease=json.loads((state/'task-leases'/(row['task_code']+'.json')).read_text())
            if lease['generation']!=row['generation'] or lease.get('run')!=str(run) or lease['phase'] not in ('branching','recovery-required','bound'):
                raise ValueError('initial publication custody changed')
            packet=repo/'.autopilot/task-packet.md'
            if hashlib.sha256(packet.read_bytes()).hexdigest()!=row['packet_sha256']:
                raise ValueError('initial publication packet changed')
            branch=subprocess.check_output(['git','-C',str(repo),'branch','--show-current'],text=True).strip()
            if branch!=values['TASK_WORK_BRANCH']:raise ValueError('initial publication branch changed')
            # Direct Python fixture callers retain their explicit authority seam.
            # The published CLI below never admits a missing process context.
            guard=admission(state,row,lease,recovery_pid) if recovery_pid is not None else nullcontext(None)
            with guard as commit:
                subprocess.run(['git','-C',str(repo),'fetch','-q','origin',values['TASK_BASE_BRANCH']],check=True,pass_fds=inherited_run_fds())
                authority(state,repo,row)
                if commit is not None:
                    lease=commit()
                    values=dict(values,TASK_LEASE_RECORD=json.dumps(lease))
            values=dict(values,INITIAL_JOB=str(path),INITIAL_RESUME='1')
            return '\n'.join(key+'='+shlex.quote(value) for key,value in values.items() if key in (*INITIAL_FIELDS,'INITIAL_JOB','INITIAL_RESUME'))
        except Busy:
            continue # A live/unknown holder does not consume the publication budget.
        except (OSError,ValueError,KeyError,TypeError,StopIteration,Fatal,subprocess.SubprocessError) as error:
            # Provider uses ValueError for unavailable REST evidence as well as
            # semantic refusals. Only its transport/budget markers are retryable.
            transient=isinstance(error,(OSError,subprocess.SubprocessError)) or (
                isinstance(error,ValueError) and any(marker in str(error) for marker in (
                    'REST evidence budget exhausted','GitHub evidence unreadable:',
                    'exact-head checks unreadable')))
            if transient:
                def failed_scan(reason=str(error)):
                    initial_attempt(path,row)
                    _initial_result(state,row['task_code'],1,'recovery scan: '+reason)
                scan_mutate(state,path,raw,task_raw,failed_scan)
            else:scan_hold(state,path,row,'initial recovery refused: '+str(error),raw,task_raw)
    return ''

if __name__=='__main__':
    op,state,*args=sys.argv[1:]
    task_protocol=op.endswith('-task-v1')
    if task_protocol:op=op[:-len('-task-v1')]
    holder=json.loads(os.environ['TASK_CUSTODY_CONTEXT']) if os.environ.get('TASK_CUSTODY_CONTEXT') else None
    if not task_protocol and op in ('update','initial-start','initial-result','initial-hold','initial-done','initial-save'):
        from task_close import records
        sid=(json.loads(os.environ['TASK_LEASE_RECORD'])['task_code'] if op=='initial-save' else args[0])
        if records.task(state,sid).get('effect_protocol'):
            raise ValueError('old Task helper cannot mutate a Task GO generation')
    if op in ('close-pr','close-sweep'):
        import argparse
        parser=argparse.ArgumentParser()
        if op=='close-pr':parser.add_argument('pr',type=int)
        parser.add_argument('repo')
        parser.add_argument('--plan');parser.add_argument('--completions');parser.add_argument('--locks')
        options=parser.parse_args(args)
        from task_close.engine import close_pr,sweep
        kwargs=dict(plan=options.plan,completions=options.completions,locks=options.locks)
        print(json.dumps(sweep(state,options.repo,**kwargs) if op=='close-sweep' else close_pr(state,options.pr,options.repo,**kwargs)))
    elif op in ('projection-working','projection-working-cleanup'):
        from task_close import records,local_projections
        with records.locked(state):
            fn=local_projections.working if op=='projection-working' else local_projections.cleanup
            print(json.dumps(fn(state,int(args[0]),int(args[1]),args[2] or None,holder)))
    elif op=='projection-context':
        from task_close import records,projections,publishers
        with records.locked(state):
            holder=projections.actor_context(state,int(args[0]),args[1],int(args[2]),args[3],int(args[4]))
            if len(args)>5 and args[5]:
                publication=args[5]
                if not re.fullmatch('[0-9a-f]{32}',publication):
                    raise ValueError('exact authenticated worker publication required')
                row=records.current(state,holder['task_code'],holder['generation'])
                record=records.load(records.member(state,
                    f'task-publications/{holder["generation"]}/{publication}.json'),65536)
                go=records.load(records.member(state,'.task-close/task-effect-go/'+publication+'.json'))
                session=publishers.authenticated_worker_peer();peer=session['peer']
                if (not isinstance(record,dict) or not isinstance(go,dict) or
                        record.get('schema')!='task-publication/v1' or record.get('phase')!='registered' or
                        record.get('kind')!='projection' or record.get('host')!='sknana' or
                        record.get('task_code')!=row['task_code'] or record.get('generation')!=row['generation'] or
                        record.get('worker_session',{}).get('peer')!=peer or
                        record.get('worker_session',{}).get('local')!=session['local'] or
                        go.get('scope')!='authenticated-worker-session/v1' or
                        go.get('publication_id')!=publication or go.get('kind')!='projection' or
                        go.get('worker_peer')!=peer or
                        go.get('token_sha256')!=record.get('worker_session',{}).get('token_sha256') or
                        go.get('run_custody_id')!=record.get('run_custody_id') or
                        go.get('source_profile_sha256')!=row['source_profile_ref']['digest']):
                    raise ValueError('worker projection context lacks its exact central GO session')
            print(json.dumps(holder))
    elif op in ('projection-register-remote','projection-plan','projection-ack','projection-settle'):
        if holder is None:raise ValueError('actual Task holder required')
        from task_close import records,projections
        with records.locked(state):
            if op=='projection-plan':value=projections.worker_plan(state,args[0],args[1],holder)
            elif op=='projection-register-remote':
                raise ValueError('remote Task projection requires its original GO settlement')
            else:
                raw=sys.stdin.buffer.read(1024*1024+1)
                if len(raw)>1024*1024:raise ValueError('bounded projection message required')
                payload=json.loads(raw)
                value=(projections.settle_remote if op=='projection-settle' else projections.worker_ack)(
                    state,args[0],args[1],holder,payload)
            print(json.dumps(value))
    elif op=='bind-locks':
        from task_close import records
        from plan_locks import Locks
        row=records.current(state,args[0],args[1])
        Locks(Path(os.environ.get('PILOT_EVIDENCE_TASKS','/home/khalid/work/codex-tasks'))/'locks',time.time(),[],lambda _:None,lambda _:True,state=state).bind(
            args[0],int(args[2]),state=state,task_generation=args[1],
            packet_sha256=records.packet(row),expected_rows=row['lock_rows'])
    elif op=='projection-seed-slot':
        if holder is None:raise ValueError('actual Task holder required')
        from task_close import records
        with records.locked(state):
            print(json.dumps(seed_slot_projection(state,args[0],args[1],int(args[2]),holder)))
    elif op in ('projection-register','projection-cleanup'):
        if holder is None:raise ValueError('actual Task holder required')
        from task_close import records,projections,custody
        if op=='projection-register':
            with records.locked(state):
                records.mutable(state,args[0],args[1],holder)
                print(json.dumps(projections.register(state,args[0],args[1],args[2:])))
        else:print(json.dumps(custody.cleanup(state,args[0],args[1],args[2:],holder)))
    elif op=='initial-pending':
        print('1' if list(initial_jobs(state,args[0])) else '')
    elif op=='initial-save':print(initial_save(state,{k:os.environ.get(k,'') for k in INITIAL_FIELDS}))
    elif op=='initial-next':
        recovery_pid=os.environ.get('TASK_RECOVERY_PID') or (args[1] if len(args)>1 else None)
        if recovery_pid is None:raise ValueError('initial recovery requires current process context before effects')
        print(initial_next(state,args[0],recovery_pid=int(recovery_pid),task_protocol=task_protocol))
    elif op=='initial-start':initial_start(state,args[0],holder)
    elif op=='initial-result':sys.exit(initial_result(state,args[0],int(args[1]),args[2],holder))
    elif op in ('initial-hold','initial-done'):
        from repair_lifecycle.creation import locked
        from repair_lifecycle.creation_recovery import require_holder
        with locked(state):
            require_holder(state,args[0],holder)
            if holder is None:raise ValueError('current Task holder context required')
            from task_close.records import mutable
            mutable(state,args[0],holder['generation'],holder)
            path=Path(state)/'initial-publications'/(args[0]+'.json');row=json.loads(path.read_text())
            if op=='initial-hold':initial_hold(state,path,row,args[1])
            else:
                row['status']='bound';save(path,row)
                (Path(state)/('ESCALATE-initial-'+args[0]+'.json')).unlink(missing_ok=True)
    elif op=='reserve':
        host,pid,*identity=args
        creator=reserve_task if task_protocol else reserve
        print(json.dumps(creator(state,sys.stdin.read(),host,int(pid),json.loads(identity[0]) if identity else None)))
    elif op=='reconcile':
        if args:
            sid=code(sys.stdin.read())
            if (Path(state)/'task-leases'/(sid+'.json')).exists():reconcile(state,sid,observed_effects)
        else:reconcile_all(state)
    elif op=='update':
        if holder is None:raise ValueError('current Task holder context required')
        print(json.dumps(update(state,args[0],args[1],holder=holder,**json.loads(args[2]))))
