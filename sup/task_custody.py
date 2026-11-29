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
import errno
from pathlib import Path
from claim_identity import dead
from pr_lifecycle import save,InstallRecoveryRefused

RECORD_LIMIT = 1024 * 1024

def record(path, *, optional=False):
    path=Path(path)
    raw=record_bytes(path,optional=optional)
    return None if raw is None else (raw,decode_record(raw))

def record_bytes(path, *, optional=False):
    from repair_lifecycle.records import read
    path=Path(path)
    try:
        raw=read(path,RECORD_LIMIT)
        if raw is None:
            if optional:
                return None
            raise FileNotFoundError(path)
        return raw
    except OSError as error:
        if error.errno==errno.ELOOP:
            raise ValueError('regular bounded repair record required: '+path.name) from error
        raise

def decode_record(raw):
    from jsonschema import Draft202012Validator, exceptions
    try:
        value=json.loads(raw.decode('utf-8'))
        Draft202012Validator({'type':'object'}).validate(value)
        return value
    except exceptions.ValidationError as error:
        raise ValueError('invalid task custody record') from error
    except RecursionError as error:
        raise ValueError('invalid task custody record') from error

def source_generation(state):
    from code_generation import source_generation as capture
    import subprocess
    try:
        return capture(Path(state).parent.parent)['generation']
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        return None

def code(text):
    values=re.findall(r'^TASK_CODE: *([A-Za-z0-9][A-Za-z0-9._-]*) *$',text,re.M)
    if len(values) != 1:
        raise ValueError('one canonical task code required')
    return values[0]
def reserve(state,text,host,pid,identity=None):
    state=Path(state);sid=code(text);root=state/'task-leases';root.mkdir(exist_ok=True)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        path=root/(sid+'.json')
        if path.exists():
            old = record(path)[1]
            if old.get('phase')=='terminal-held':
                from task_terminal import problem
                if problem(state, text.encode()) is None:
                    old['phase'] = 'released'
                    save(path, old)
        if path.exists():
            old = record(path)[1]
            unavailable = old.get('phase') not in ('released', 'recovered')
            merged = old.get('terminal') == 'merged'
            if unavailable or merged:
                raise ValueError('task already has custody or bound PR')
        if identity is None:
            import psutil
            identity=dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time(),observed=time.time())
        source=source_generation(state)
        row=dict(task_code=sid,packet=text,host=host,identity=identity,generation=uuid.uuid4().hex,
                 source_generation=source,source_generation_status='pinned' if source else 'generation-unpinned',
                 phase='reserved',branch='codex/'+sid.lower(),pr=None)
        save(path,row);(root/(sid+'.md')).write_text(text);return row

def update(state,sid,generation,holder=None,**fields):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / 'task-leases' / (sid + '.json')
        row = record(path)[1]
        from repair_lifecycle.creation_recovery import require_holder
        row = require_holder(state, sid, holder)
        if row['generation']!=generation:raise ValueError('stale task lease')
        if fields.get('phase')=='bound' and row.get('source_generation') is not None:
            current=source_generation(state)
            if current!=row['source_generation']:raise ValueError('tooling generation changed before task release')
        if fields.get('phase')=='terminal-held':
            from task_terminal import hold
            hold(state,row['packet'].encode(),'terminal-task-incident',fields['incident'])
        row.update(fields);save(path,row)
        if row['phase']=='released':path.with_suffix('.md').unlink(missing_ok=True)
        return row

def reconcile(state,sid,effects):
    """effects returns False only after complete authoritative branch/PR census."""
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = state / 'task-leases' / (sid + '.json')
        row = record(path)[1]
        # Terminal close owns this Task from its durable intent through completion.
        # A legacy sweep must leave both the intent and its Task for close.reconcile.
        barrier=state/'.task-close'/'by-task'/(sid+'-'+row.get('generation','')+'.json')
        terminal_close = barrier.exists() or (
            row.get('phase') == 'terminal' and 'terminal_event' in row)
        if terminal_close:
            return False
        if row['phase'] in ('released','recovered','terminal-held') or not dead(state,row['host'],row['identity']):return False
    # Remote census is observation, never custody of the global claim mutex.
    terminal=terminal_pr(row) if row.get('pr') else None
    effect=None if terminal else effects(row)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=record(path)[1]
        if current != row or not dead(state, row['host'], row['identity']):
            return False
        barrier=state/'.task-close'/'by-task'/(sid+'-'+current.get('generation','')+'.json')
        terminal_close = barrier.exists() or (
            current.get('phase') == 'terminal' and 'terminal_event' in current)
        if terminal_close:
            return False
        if terminal:
            row.update(phase='released', terminal=terminal)
            save(path, row)
            path.with_suffix('.md').unlink(missing_ok=True)
            return True
        if effect is not False:
            row['phase']='recovery-required';save(path,row);return False
        queue=state/'priority-queue';queue.mkdir(exist_ok=True);dest=queue/('00-recovered-'+sid+'.md')
        if (dest.exists() and
                record_bytes(dest).decode('utf-8') != row['packet']):
            raise ValueError('recovery queue conflict')
        dest.write_text(row['packet'])
        row['phase'] = 'recovered'
        save(path, row)
        path.with_suffix('.md').unlink(missing_ok=True)
        return True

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
    for path in (Path(state) / 'task-leases').glob('*.json'):
        try:reconcile(state,path.stem,observed_effects)
        except (OSError,ValueError,KeyError,TypeError):continue

def protects(state,run):
    for path in (Path(state)/'initial-publications').glob('*.json'):
        try:
            job=record(path)[1]
            if job['status']!='bound' and job['values']['W']==str(run):return True
        except (OSError,ValueError,KeyError,TypeError):return True
    for path in (Path(state) / 'task-leases').glob('*.json'):
        try:
            row=record(path)[1]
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
        raw = None
        task_raw = None
        try:
            try:
                task_raw=record_bytes(Path(state)/'task-leases'/(path.stem+'.json'),optional=True)
            except (OSError,ValueError) as error:
                raise ValueError('invalid task lease: '+str(error)) from error
            if path.is_symlink() or not path.is_file():raise ValueError('job must be a regular non-symlink file')
            raw=record_bytes(path)
            row=decode_record(raw)
            if row.get('status') in ('bound','terminal-held'):continue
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
    with nullcontext() if locked else claim_lock(state):
        try:
            if record_bytes(path) != raw:
                return False
            task_path = Path(state) / 'task-leases' / (path.stem + '.json')
            if record_bytes(task_path, optional=True) != task_raw:
                return False
        except (OSError, ValueError):
            # A snapshot that is now oversized or unreadable is a refused mutation, not a scan abort.
            return False
        action()
        return True


def initial_attempt(path, row):
    row.update(attempt=row.get('attempt',0)+1,last_attempt=time.time())
    row['next_attempt_at']=row['last_attempt']+60*row['attempt']
    save(path,row)

def initial_start(state, sid, holder=None):
    from repair_lifecycle.creation import locked
    from repair_lifecycle.creation_recovery import require_holder
    with locked(state):
        require_holder(state,sid,holder)
        for path,row in initial_jobs(state,None,sid,locked=True):
            initial_attempt(path,row);return
        raise ValueError('initial publication held or in retry backoff')

def initial_result(state, sid, rc, stage, holder=None):
    from repair_lifecycle.creation import locked
    from repair_lifecycle.creation_recovery import require_holder
    with locked(state):
        require_holder(state,sid,holder)
        return _initial_result(state,sid,rc,stage)

def _initial_result(state,sid,rc,stage):
    path = Path(state) / 'initial-publications' / (sid + '.json')
    row = record(path)[1]
    if row['status']=='bound':return int(rc)
    if row['status']=='terminal-held':return int(rc) or 1
    reason='initial publication incomplete at '+stage+' (rc='+str(rc)+')'
    row.update(last_error=reason,next_attempt_at=time.time()+60*row['attempt'])
    if row['attempt']>=3:initial_hold(state,path,row,reason+'; retry budget exhausted')
    else:save(path,row);initial_alert(state,path,row,reason)
    return int(rc) or 1

def initial_save(state, values):
    import hashlib, subprocess
    state = Path(state)
    lease = json.loads(values['TASK_LEASE_RECORD'])
    sid = lease['task_code']
    run = Path(values['W'])
    packet = run / 'repo/.autopilot/task-packet.md'
    if code(packet.read_text())!=sid or packet.read_text()!=lease['packet']:
        raise ValueError('initial publication packet differs from custody')
    root=state/'initial-publications';root.mkdir(exist_ok=True)
    path=root/(sid+'.json')
    if path.exists():
        old = record(path)[1]
        if old['generation']!=lease['generation'] or old['values']['W']!=str(run):
            raise ValueError('initial publication already has custody')
        return path
    save(path,dict(task_code=sid,generation=lease['generation'],status='pending',attempt=0,
                   packet_sha256=hashlib.sha256(packet.read_bytes()).hexdigest(),
                   head=subprocess.check_output(['git','-C',str(run/'repo'),'rev-parse','HEAD'],text=True).strip(),values=values))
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
    locks=Locks(tasks/'locks',time.time(),open_prs,lambda pr:'OPEN',lambda sid:True)
    with locks.transaction():
        held={r['path']:r for _,r in locks.records()}
        if any(held.get(p,{}).get('slice_id',sid)!=sid for p in s.get('lock_files',[])):
            raise ValueError('initial publication lock has another owner')
        missing=[p for p in s.get('lock_files',[]) if p not in held]
        if missing:locks.acquire(sid,missing)

def initial_next(state, slot, authority=initial_authority, *, recovery_pid=None):
    import hashlib, shlex, subprocess
    from plan_errors import Fatal
    from repair_lifecycle.creation_recovery import admission, Busy, inherited_run_fds
    from contextlib import nullcontext
    state=Path(state)
    for path,row in initial_jobs(state,slot):
        raw = None
        task_raw = None
        try:
            raw = record_bytes(path)
            task_path = state / 'task-leases' / (row['task_code'] + '.json')
            task_raw = record_bytes(task_path)
            from repair_lifecycle.creation import locked
            from repair_lifecycle.creation_recovery import settle
            with locked(state):
                settle(state,row['task_code'])
                raw = record_bytes(path)
                row=decode_record(raw)
                task_path = state / 'task-leases' / (row['task_code'] + '.json')
                task_raw = record_bytes(task_path)
            values = row['values']
            run = Path(values['W'])
            repo = run / 'repo'
            if run.is_symlink() or repo.is_symlink() or run.parent.resolve()!=(state.parent/'baloot-runs').resolve():
                raise ValueError('unsafe initial publication run')
            lease_path = state / 'task-leases' / (row['task_code'] + '.json')
            lease = record(lease_path)[1]
            if lease['generation']!=row['generation'] or lease.get('run')!=str(run) or lease['phase'] not in ('branching','recovery-required','bound'):
                raise ValueError('initial publication custody changed')
            packet=repo/'.autopilot/task-packet.md'
            if hashlib.sha256(packet.read_bytes()).hexdigest()!=row['packet_sha256']:
                raise ValueError('initial publication packet changed')
            branch=subprocess.check_output(['git','-C',str(repo),'branch','--show-current'],text=True).strip()
            if branch != values['TASK_WORK_BRANCH']:
                raise ValueError('initial publication branch changed')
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
    try:
        op,state,*args=sys.argv[1:]
        holder=json.loads(os.environ['TASK_CUSTODY_CONTEXT']) if os.environ.get('TASK_CUSTODY_CONTEXT') else None
        if op=='initial-pending':
            from repair_lifecycle.creation import locked
            with locked(state):
                print('1' if list(initial_jobs(state,args[0],locked=True)) else '')
        elif op == 'initial-save':
            print(initial_save(state, {k: os.environ.get(k, '') for k in INITIAL_FIELDS}))
        elif op=='initial-next':
            recovery_pid=os.environ.get('TASK_RECOVERY_PID') or (args[1] if len(args)>1 else None)
            if recovery_pid is None:raise ValueError('initial recovery requires current process context before effects')
            print(initial_next(state,args[0],recovery_pid=int(recovery_pid)))
        elif op=='initial-start':initial_start(state,args[0],holder)
        elif op=='initial-result':sys.exit(initial_result(state,args[0],int(args[1]),args[2],holder))
        elif op in ('initial-hold','initial-done'):
            from repair_lifecycle.creation import locked
            from repair_lifecycle.creation_recovery import require_holder
            with locked(state):
                require_holder(state,args[0],holder)
                path = Path(state) / 'initial-publications' / (args[0] + '.json')
                row = record(path)[1]
                if op == 'initial-hold':
                    initial_hold(state, path, row, args[1])
                else:
                    row['status'] = 'bound'
                    save(path, row)
                    alert = Path(state) / ('ESCALATE-initial-' + args[0] + '.json')
                    alert.unlink(missing_ok=True)
        elif op == 'reserve':
            host, pid, *identity = args
            lease = reserve(
                state,
                sys.stdin.read(),
                host,
                int(pid),
                json.loads(identity[0]) if identity else None,
            )
            print(json.dumps(lease))
        elif op=='reconcile':
            if args:
                sid=code(sys.stdin.read())
                if (Path(state)/'task-leases'/(sid+'.json')).exists():reconcile(state,sid,observed_effects)
            else:reconcile_all(state)
        elif op=='update':print(json.dumps(update(state,args[0],args[1],holder=holder,**json.loads(args[2]))))
    except InstallRecoveryRefused as error:
        print('state install recovery refused: '+str(error),file=sys.stderr);sys.exit(1)
