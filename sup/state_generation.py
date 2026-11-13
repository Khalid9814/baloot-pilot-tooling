"""Content-based state transfer under the writers' stable claim mutex.

The sender snapshots complete regular records; receiver stages and verifies every
byte, then compares destination hashes to its pre-transfer baseline under the
same mutex before replacing any file. Active PR custody excludes worker output.
Policy decisions use decision_inventory's single immutable generation contract.
Evidence pairs use central custody and current-head/run binding; unresolved
pairs are preserved and quarantined without stopping unrelated state transfer.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,fcntl,hashlib,json,math,os,re,stat,subprocess,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EXCLUDED={'load-level','watchdog','.last-clean','.last-deep-clean','host-capacity','claims','priority-queue','dedicated-queue','merged','current','main-baseline.json','sknana-log.txt','gh-status.txt','sync-result.json','state-generation.json'}
# These are observations/artifacts of this host, not shared PR records. In
# particular isolation contains large, actively written proxy/command traces.
EXCLUDED.update({'isolation','gh','gate-logs','git-config-guards','owner-telegram',
    'sknana-working.txt','sknana-working.json','host-deps-sknana.txt'})
def two_way(name):return bool(re.match(r'(evidence|last-block|fixcount)-',name))
def central_epoch(name):
    # prep.lifecycle() routes even worker operations to the central transaction.
    # Its epoch and compatibility count are replicas here, never slot output.
    return bool(re.fullmatch(r'(?:pr-lifecycle-[0-9]+\.json|nochange-count-[0-9]+)',name))
def selected(name):
    p=Path(name)
    return (bool(p.parts) and not p.is_absolute() and '..' not in p.parts and p.parts[0] not in EXCLUDED and
        not any(x.startswith('.') or x.endswith(('.lock','.mutex','.tmp','.log')) for x in p.parts) and
        not p.parts[0].startswith(('priority-task','ALERTS','claimlock-','working-','ESCALATE-','botreq','ready-at-','gatepass-','arwait-','mainred-','load-paused-','choose-','github-ci-only','owner-approved-github-')) and
        p.parts[0] not in ('focus-only.txt','no-light-gate-codes','decision-generation.json','decision-current.json'))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def evidence_pr(name):
    match=re.fullmatch(r'evidence-([0-9]+)\.md(?:\.identity\.json)?',name)
    return match[1] if match else None
def evidence_names(pr):return ('evidence-'+pr+'.md','evidence-'+pr+'.md.identity.json')
def custody(state,files,host):
    """Observation only: never transfer or retire another host's claim markers."""
    result={}
    for pr in {evidence_pr(n) for n in files}-{None}:
        row={};claim=state/('claimlock-'+pr)
        try:
            if claim.is_symlink():raise ValueError('symlink claim')
            paths=[claim/n for n in ('holder','identity.json','generation')]
            if any(p.is_symlink() for p in paths):raise ValueError('symlink claim metadata')
            owner,pid=paths[0].read_text().split();identity=json.loads(paths[1].read_text())
            generation=paths[2].read_text().strip()
            if owner not in ('khalidWorks','sknana') or type(identity['pid']) is not int or identity['pid']!=int(pid) or int(pid)<=0 or not identity['boot'] or type(identity['created']) not in (int,float) or not math.isfinite(identity['created']) or identity['created']<=0 or not re.fullmatch('[0-9a-f]{32}',generation):raise ValueError('invalid claim')
            working=state/('working-'+pr)
            if working.is_symlink():raise ValueError('symlink working marker')
            if working.exists():
                value=json.loads(working.read_text())
                if value!=int(pid) and value!=identity:raise ValueError('working owner differs')
            row['claim']=dict(host=owner,identity=identity,generation=generation,since=paths[2].stat().st_mtime)
        except (OSError,ValueError,KeyError,TypeError):pass
        try:
            name,side=evidence_names(pr);sealed=json.loads(base64.b64decode(files[side]['data'],validate=True))
            run=sealed['run']
            if not isinstance(run,str) or not re.fullmatch(r'prep[0-9]+\.[A-Za-z0-9]+',run):raise ValueError('invalid run')
            root=state.parent/'baloot-runs'/run;receipt=root/'gate-run.json'
            if root.parent.is_symlink() or root.is_symlink() or receipt.is_symlink():raise ValueError('symlink run receipt')
            gate=json.loads(receipt.read_text())
            if not isinstance(gate,dict) or gate.get('complete') is not True or gate.get('head')!=sealed['head']:raise ValueError('unbound run receipt')
            row['producer']=dict(host=host,run=run,head=gate['head'],completed=receipt.stat().st_mtime)
        except (OSError,ValueError,KeyError,TypeError):pass
        # Task leases can further narrow a claim to an exact producing attempt.
        row['leases']=[]
        for path in sorted((state/'task-leases').glob('*.json')):
            try:
                if path.is_symlink():raise ValueError('symlink lease')
                lease=json.loads(path.read_text())
                if not isinstance(lease,dict):raise ValueError('invalid lease')
                if str(lease.get('pr'))==pr and lease.get('phase') not in ('released','recovered'):
                    row['leases'].append({k:lease.get(k) for k in ('host','run','identity','generation','phase')})
            except (OSError,ValueError,TypeError):row['leases'].append({'invalid':True})
        result[pr]=row
    return result
def current_heads(local,remote):
    heads={}
    for pr in {evidence_pr(n) for n in local['files']|remote['files']}-{None}:
        names=evidence_names(pr)
        if all(local['files'].get(n)==remote['files'].get(n) for n in names):continue
        if not remote.get('custody',{}).get(pr,{}).get('claim'):continue
        try:
            answer=subprocess.run(['gh','pr','view',pr,'-R','Khalid9814/baloot-platform','--json','headRefOid','--jq','.headRefOid'],capture_output=True,text=True,timeout=10,check=True,env=dict(os.environ,GH_NOCACHE='1'))
            head=answer.stdout.strip()
            if re.fullmatch('[0-9a-f]{40}',head):heads[pr]=head
        except (OSError,subprocess.SubprocessError):pass
    return heads
def bound_evidence(record,pr,claim,head,central_leases=()):
    try:
        name,side=evidence_names(pr);raw=base64.b64decode(record['files'][name]['data'],validate=True)
        sealed=json.loads(base64.b64decode(record['files'][side]['data'],validate=True))
        producer=record['custody'][pr]['producer']
        # Central leases are authority; a worker's stale lease replica is not.
        leases=central_leases
        return (bool(raw.strip()) and sealed.get('version')==1 and sealed.get('pr')==int(pr) and
            sealed.get('head')==head and bool(re.fullmatch('[0-9a-f]{40}',head or '')) and sealed.get('sha256')==sha(raw) and
            producer['host']==claim['host'] and producer['run']==sealed.get('run') and producer['head']==head and
            producer['completed']>=claim['since'] and all(l.get('host')==claim['host'] and l.get('run')==sealed['run'] and
                all(l.get('identity',{}).get(k)==claim['identity'][k] for k in ('pid','boot','created')) for l in leases))
    except (ValueError,KeyError,TypeError,AttributeError):return False
def sync_stage(path):
    with path.open('rb') as stream:os.fsync(stream.fileno())
def revision(files):return sha(json.dumps({n:r['sha256'] for n,r in files.items()},sort_keys=True,separators=(',',':')).encode())
def authoritative(name,pr):
    # Source authority only. Inventories, delivery state, claim/fairness stamps
    # and attempts are derived bookkeeping, even if their names contain the PR.
    return (name.startswith('task-terminal') or name in {'fix-round-limit','no-light-gate-codes','focus-only.txt','prep-first.txt',
                     'owner-approval-mode','owner-approval-cutover.json','owner-preapproved-github.tsv'} or
        bool(re.fullmatch(r'(?:evidence|guidance|fixcount|last-block|nochange-real|nochange-count|nochange-sig|pr-lifecycle|owner-scope|owner-continue|owner-approved-github|github-ci-only|squash|packet-amendment|pending-squash|ESCALATE)-'+re.escape(str(pr))+r'(?:\.md(?:\.identity\.json)?|\.json|\.bundle)?',name)) or
        bool(re.fullmatch(r'owner-grants/(?:continue|scope)-'+re.escape(str(pr))+r'-[0-9a-f]{64}\.json',name)))
def snapshot(state,host=None):
    state=state_root(state);files={}
    for parent,dirs,names in os.walk(state,followlinks=False):
        dirs[:]=[n for n in dirs if selected((Path(parent)/n).relative_to(state)) and not (Path(parent)/n).is_symlink()]
        for filename in names:
            path=Path(parent)/filename;name=path.relative_to(state).as_posix()
            if not selected(name):continue
            try:
                before=path.lstat()
                if not stat.S_ISREG(before.st_mode):continue
                raw=path.read_bytes();after=path.lstat()
            except FileNotFoundError as exc:raise ValueError('source state disappeared during snapshot: '+name) from exc
            if (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('source state changed during snapshot: '+name)
            files[name]=dict(data=base64.b64encode(raw).decode(),sha256=sha(raw))
    # Some source decisions deliberately do not travel in
    # the general state exchange. Include them in revision metadata, without
    # changing the transfer inventory or importing another host's escalation.
    authority={}
    for path in state.iterdir():
        if path.name in files or selected(path.name):continue
        match=re.fullmatch(r'(?:github-ci-only|owner-approved-github)-([0-9]+)',path.name)
        if not (match or authoritative(path.name,'')):continue
        if path.is_symlink():raise ValueError('symlink authority: '+path.name)
        if path.is_file():
            before=path.stat();raw=path.read_bytes();after=path.stat()
            if (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('source authority changed during snapshot: '+path.name)
            authority[path.name]=dict(sha256=sha(raw))
    host=host or os.environ.get('BALOOT_HOST','unknown')
    return dict(version=1,files=files,authority=authority,revision=revision(files),host=host,custody=custody(state,files,host))
def pr_revision(record,pr):
    # Presence/content/deletion of source authority counts, never cache churn.
    files=dict(record['files'],**record.get('authority',{}))
    return revision({n:r for n,r in files.items() if authoritative(n,pr)})
def escalation_revision(state,pr):
    # Escalations are central, host-local authority, never synchronized from a
    # worker's old incident copies. Guard them separately across the same sync.
    files={}
    for path in Path(state).glob('ESCALATE-'+str(pr)+'*'):
        if not re.fullmatch(r'ESCALATE-'+re.escape(str(pr))+r'(?:[.-].*)?',path.name):continue
        if path.is_symlink() or not path.is_file():raise ValueError('invalid escalation authority: '+path.name)
        files[path.name]=dict(sha256=sha(path.read_bytes()))
    return revision(files)
def state_root(state):
    """Anchor routing at the launcher's reviewed runtime, never at a member link.

    The central live pilot alias survives inside the pinned namespace. Its state
    bind is the SAME directory as BALOOT_STATE, not a conflict. Worker callers
    supply their physical custody directory; generation runtime links are code
    routing and must never become permission to follow links inside state.
    """
    state=Path(state)
    if os.environ.get('AP3_LANDED_GENERATION'):
        expected=Path(os.environ['BALOOT_STATE'])
        reviewed=Path(os.environ['AP3_DEPLOYMENT'])/'runtime/baloot-state'
        if expected.is_symlink() or not expected.samefile(reviewed) or not state.samefile(expected):
            raise ValueError('state root differs from reviewed runtime')
        return expected.resolve(strict=True)
    if state.is_symlink():raise ValueError('symlink state root outside reviewed runtime')
    return state.resolve(strict=True)

def checked_member(state,path,label):
    # Check ONLY members: parents above the trusted root can be runtime routing.
    relative=path.relative_to(state)
    for member in (relative,*relative.parents):
        if member==Path('.'):continue
        if (state/member).is_symlink():raise ValueError('symlink '+label+': '+str(relative))
    return path

def install(state,incoming,baseline,exact_pr=None):
    state=state_root(state);staged=[]
    if not isinstance(incoming,dict) or incoming.get('version')!=1 or not isinstance(incoming.get('files'),dict):raise ValueError('invalid state manifest')
    def allowed(name):
        if exact_pr is None:return selected(name)
        # Same authority as pr_revision(snapshot), including excluded source
        # controls, but never host-local escalations or arbitrary excluded paths.
        return (authoritative(name,exact_pr) and (selected(name) or name in ('focus-only.txt','no-light-gate-codes') or
            bool(re.fullmatch(r'(?:github-ci-only|owner-approved-github)-'+re.escape(str(exact_pr)),name))))
    if exact_pr is not None:
        baseline=dict(baseline,files=dict(baseline['files'],**baseline.get('authority',{})))
    # Revision can be recomputed by a caller staging a new snapshot; bytes and
    # individual hashes are always verified, independent of metadata clocks.
    try:
        for name,row in incoming['files'].items():
            if not allowed(name):raise ValueError('unsafe state member: '+name)
            raw=base64.b64decode(row['data'],validate=True)
            if sha(raw)!=row['sha256']:raise ValueError('state content hash differs: '+name)
            path=state/name
            checked_member(state,path,'state destination')
            # Revalidate these too under the mutex, but do not fsync/replace
            # thousands of identical lastclaim records on every periodic pull.
            if row==baseline['files'].get(name):
                staged.append((name,None,path));continue
            path.parent.mkdir(parents=True,exist_ok=True)
            fd,tmp=tempfile.mkstemp(prefix='.state-stage-',dir=path.parent)
            staged.append((name,Path(tmp),path))
            with os.fdopen(fd,'wb') as stream:stream.write(raw)
        # Retain the durability barrier before installation, but let the disk
        # flush a batch of small records together instead of serial barriers.
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(sync_stage,(tmp for _,tmp,_ in staged if tmp is not None)))
        with checked_member(state,state/'.claimlock.mutex','state mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            current=snapshot(state,baseline.get('host'));deferred=set();resolved=set()
            from pr_lifecycle import save
            for pr,conflict in incoming.get('evidence_conflicts',{}).items():
                if not re.fullmatch('[0-9]+',pr):raise ValueError('invalid evidence conflict PR')
                names=evidence_names(pr)
                # Preserve both complete versions before any canonical replacement.
                for version,files in conflict['versions'].items():
                    if version not in ('local','remote'):raise ValueError('invalid conflict version')
                    if any(n not in names for n in files):raise ValueError('invalid conflict member')
                    backup=state/'.state-conflicts'/('evidence-'+pr)/revision(files)/version
                    for name,row in files.items():
                        raw=base64.b64decode(row['data'],validate=True)
                        if sha(raw)!=row['sha256']:raise ValueError('conflict backup hash differs: '+name)
                        path=backup/name
                        checked_member(state,path,'conflict backup')
                        path.parent.mkdir(parents=True,exist_ok=True)
                        if path.exists() and path.read_bytes()!=raw:raise ValueError('conflict backup differs')
                        if not path.exists():
                            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as stream:
                                stream.write(raw);stream.flush();os.fsync(stream.fileno())
                raced=(current.get('custody',{}).get(pr)!=baseline.get('custody',{}).get(pr) or
                       any(current['files'].get(n)!=baseline['files'].get(n) for n in names))
                winner=conflict['winner'];central=conflict.get('central',{})
                verified=(winner in ('local','remote') and
                    bound_evidence(dict(files=conflict['versions'][winner],custody={pr:conflict.get('producer',{})}),
                                   pr,central.get('claim',{}),conflict.get('head'),central.get('leases',[])) and
                    all(incoming['files'].get(n)==conflict['versions'][winner].get(n) for n in names) and
                    (baseline.get('host')!='khalidWorks' or current.get('custody',{}).get(pr)==central))
                if not verified or raced:
                    deferred.update(names)
                    reason='custody/evidence changed during transfer' if raced else conflict['reason'] if winner is None else 'custody/binding resolution did not verify'
                    status='quarantined'
                else:resolved.update(names);reason=conflict['reason'];status='resolved'
                alert=dict(version=1,pr=int(pr),status=status,reason=reason,backup='.state-conflicts/evidence-'+pr)
                save(checked_member(state,state/('ALERTS-state-evidence-'+pr+'.json'),'evidence alert'),alert)
                print('STATE-EVIDENCE '+status+': PR #'+pr+' '+reason+'; preserved '+alert['backup'],file=sys.stderr)
            if exact_pr is not None:current=dict(current,files=dict(current['files'],**current.get('authority',{})))
            def owned(name):
                # A local (including legacy) custody marker cannot veto a
                # central epoch update. Keep conflict checks and revision hashes
                # for these records, and custody protection for worker output.
                if central_epoch(name):return False
                if exact_pr is not None:return (state/('claimlock-'+str(exact_pr))).exists() or (state/('working-'+str(exact_pr))).exists()
                match=re.search(r'(?:evidence|guidance|fixcount|owner-continue|lastclaim|last-block|pr-lifecycle|publication)-([0-9]+)',name)
                return bool(match and ((state/('claimlock-'+match[1])).exists() or (state/('working-'+match[1])).exists()))
            for name,_,path in staged:
                if name in deferred:continue
                if name in resolved:continue
                if owned(name):deferred.add(name);continue
                if current['files'].get(name)!=baseline['files'].get(name):raise ValueError('destination revision changed during transfer: '+name)
            for name in incoming.get('deleted',[]):
                if isinstance(name,str) and owned(name):deferred.add(name);continue
                if not isinstance(name,str) or not allowed(name) or current['files'].get(name)!=baseline['files'].get(name):raise ValueError('invalid/conflicting state deletion: '+str(name))
                checked_member(state,state/name,'state deletion')
            for name,tmp,path in staged:
                if name not in deferred and tmp is not None:os.replace(tmp,path)
            for name in incoming.get('deleted',[]):
                if name not in deferred:(state/name).unlink(missing_ok=True)
            changed=any(tmp is not None and name not in deferred for name,tmp,_ in staged) or any(name not in deferred for name in incoming.get('deleted',[]))
            result=snapshot(state) if changed else current
            if exact_pr is not None:return result
            save(checked_member(state,state/'state-generation.json','state receipt'),dict(version=1,revision=revision(incoming['files']),installed_revision=result['revision'],received_hashes={n:r['sha256'] for n,r in incoming['files'].items() if n not in deferred},deferred=sorted(deferred)))
            return result
    finally:
        for _,tmp,_ in staged:
            if tmp is not None:tmp.unlink(missing_ok=True)

def main():
    op,state,*rest=sys.argv[1:];state=Path(state)
    if op=='snapshot':
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);print(json.dumps(snapshot(state,rest[0] if rest else None)))
    elif op=='baseline':
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);Path(rest[0]).write_text(json.dumps(snapshot(state,rest[1] if len(rest)>1 else None)))
    elif op=='install':print(json.dumps(install(state,json.load(sys.stdin),json.loads(Path(rest[0]).read_text()))))
    elif op=='exchange':
        path=state/'state-generation.json'
        remote=json.load(sys.stdin)
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            previous=json.loads(path.read_text()).get('received_hashes',{}) if path.exists() else {}
            local=snapshot(state,rest[0] if rest else None)
        print(json.dumps(exchange(local,remote,previous,current_heads(local,remote))))
    elif op=='receive':
        value=json.load(sys.stdin);print(json.dumps(install(state,value['incoming'],value['baseline'])))
    elif op=='revision':print(pr_revision(snapshot(state),rest[0]))
    elif op=='escalation-revision':print(escalation_revision(state,rest[0]))

def exchange(local,remote,previous=None,heads=None):
    # cmdlink runs on the worker: remote is the central khalidWorks state.
    # Guidance and claim/fairness stamps have that single writer, including on
    # the first pull after migrating from tar (no received_hashes exists yet).
    # Only worker evidence/counters need two-way conflict detection.
    previous=previous or {};pull={};push={};deleted=[];conflicts={};handled=set()
    for pr in {evidence_pr(n) for n in local['files']|remote['files']}-{None}:
        names=evidence_names(pr)
        ours={n:local['files'][n] for n in names if n in local['files']}
        theirs={n:remote['files'][n] for n in names if n in remote['files']}
        if ours==theirs:continue
        claim=remote.get('custody',{}).get(pr,{}).get('claim')
        # Preserve legacy one-sided publication when there is no competing copy
        # or custody. Any pair conflict is handled together, including sidecars.
        if not (ours and theirs) and not claim:continue
        candidates=[side for side,record in (('local',local),('remote',remote))
                    if claim and bound_evidence(record,pr,claim,(heads or {}).get(pr),remote['custody'][pr].get('leases',[]))]
        winner=candidates[0] if len(candidates)==1 else None
        reason=('verified '+claim['host']+' claim '+claim['generation']+' run/head binding' if winner else
                'custody/current-head/run binding cannot choose evidence; PR evidence quarantined')
        producer=(local if winner=='local' else remote).get('custody',{}).get(pr,{}) if winner else {}
        conflicts[pr]=dict(winner=winner,reason=reason,versions=dict(local=ours,remote=theirs),
                          central=remote.get('custody',{}).get(pr,{}),producer=producer,head=(heads or {}).get(pr))
        handled.update(names)
        if winner:
            chosen=ours if winner=='local' else theirs
            pull.update(chosen);push.update(chosen)
    for name,row in remote['files'].items():
        if name in handled:continue
        ours=local['files'].get(name);prior=previous.get(name)
        if ours and ours['sha256']!=row['sha256']:
            if ours['sha256']==prior:pull[name]=row
            elif not two_way(name):pull[name]=row
            elif row['sha256']==prior:push[name]=ours
            else:raise ValueError('conflicting state revisions; preserve both: '+name)
        else:pull[name]=row
    for name,row in local['files'].items():
        if name in handled:continue
        if name not in remote['files'] and previous.get(name)==row['sha256']:
            deleted.append(name);continue
        if name not in remote['files'] and two_way(name):push[name]=row
    return dict(pull=dict(version=1,files=pull,deleted=deleted,revision=revision(pull),evidence_conflicts=conflicts),push=dict(version=1,files=push,revision=revision(push),evidence_conflicts=conflicts))

if __name__=='__main__':main()
