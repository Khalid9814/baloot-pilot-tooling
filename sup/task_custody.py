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
    state=Path(state);sid=code(text);root=state/'task-leases';root.mkdir(exist_ok=True)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        path=root/(sid+'.json')
        if path.exists():
            old=json.loads(path.read_text())
            if old.get('phase')=='terminal-held':
                from task_terminal import problem
                if problem(state,text.encode()) is None:old['phase']='released';save(path,old)
        if path.exists() and (json.loads(path.read_text()).get('phase') not in ('released','recovered') or json.loads(path.read_text()).get('terminal')=='merged'):raise ValueError('task already has custody or bound PR')
        if identity is None:
            import psutil
            identity=dict(pid=pid,boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process(pid).create_time(),observed=time.time())
        row=dict(task_code=sid,packet=text,host=host,identity=identity,generation=uuid.uuid4().hex,phase='reserved',branch='codex/'+sid.lower(),pr=None)
        save(path,row);(root/(sid+'.md')).write_text(text);return row

def update(state,sid,generation,**fields):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);path=state/'task-leases'/(sid+'.json');row=json.loads(path.read_text())
        if row['generation']!=generation:raise ValueError('stale task lease')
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
        fcntl.flock(lock,fcntl.LOCK_EX);path=state/'task-leases'/(sid+'.json');row=json.loads(path.read_text())
        if row['phase'] in ('released','recovered','terminal-held') or not dead(state,row['host'],row['identity']):return False
    # Remote census is observation, never custody of the global claim mutex.
    terminal=terminal_pr(row) if row.get('pr') else None
    effect=None if terminal else effects(row)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=json.loads(path.read_text())
        if current!=row or not dead(state,row['host'],row['identity']):return False
        if terminal:
            row.update(phase='released',terminal=terminal);save(path,row);path.with_suffix('.md').unlink(missing_ok=True);return True
        if effect is not False:
            row['phase']='recovery-required';save(path,row);return False
        queue=state/'priority-queue';queue.mkdir(exist_ok=True);dest=queue/('00-recovered-'+sid+'.md')
        if dest.exists() and dest.read_text()!=row['packet']:raise ValueError('recovery queue conflict')
        dest.write_text(row['packet']);row['phase']='recovered';save(path,row);path.with_suffix('.md').unlink(missing_ok=True);return True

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
    for path in (Path(state)/'task-leases').glob('*.json'):
        try:
            row=json.loads(path.read_text())
            if row.get('phase') not in ('released','recovered','bound') and row.get('run')==str(run):return True
        except (OSError,ValueError):return True
    return False

if __name__=='__main__':
    op,state,*args=sys.argv[1:]
    if op=='reserve':
        host,pid,*identity=args;print(json.dumps(reserve(state,sys.stdin.read(),host,int(pid),json.loads(identity[0]) if identity else None)))
    elif op=='reconcile':
        if args:
            sid=code(sys.stdin.read())
            if (Path(state)/'task-leases'/(sid+'.json')).exists():reconcile(state,sid,observed_effects)
        else:reconcile_all(state)
    elif op=='update':print(json.dumps(update(state,args[0],args[1],**json.loads(args[2]))))
