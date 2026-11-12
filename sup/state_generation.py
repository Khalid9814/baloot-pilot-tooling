"""Content-based state transfer under the writers' stable claim mutex.

The sender snapshots complete regular records; receiver stages and verifies every
byte, then compares destination hashes to its pre-transfer baseline under the
same mutex before replacing any file. Active PR custody excludes worker output.
Policy decisions use decision_inventory's single immutable generation contract.
"""
import base64,fcntl,hashlib,json,os,re,stat,sys,tempfile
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
def snapshot(state):
    state=Path(state);files={}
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
    return dict(version=1,files=files,authority=authority,revision=revision(files))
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
def install(state,incoming,baseline,exact_pr=None):
    state=Path(state);staged=[]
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
            if path.is_symlink() or any(p.is_symlink() for p in path.parents if p!=state):raise ValueError('symlink state destination: '+name)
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
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            current=snapshot(state);deferred=set()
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
                if owned(name):deferred.add(name);continue
                if current['files'].get(name)!=baseline['files'].get(name):raise ValueError('destination revision changed during transfer: '+name)
            for name in incoming.get('deleted',[]):
                if isinstance(name,str) and owned(name):deferred.add(name);continue
                if not isinstance(name,str) or not allowed(name) or current['files'].get(name)!=baseline['files'].get(name):raise ValueError('invalid/conflicting state deletion: '+str(name))
            for name,tmp,path in staged:
                if name not in deferred and tmp is not None:os.replace(tmp,path)
            for name in incoming.get('deleted',[]):
                if name not in deferred:(state/name).unlink(missing_ok=True)
            changed=any(tmp is not None and name not in deferred for name,tmp,_ in staged) or any(name not in deferred for name in incoming.get('deleted',[]))
            result=snapshot(state) if changed else current
            if exact_pr is not None:return result
            from pr_lifecycle import save
            save(state/'state-generation.json',dict(version=1,revision=revision(incoming['files']),installed_revision=result['revision'],received_hashes={n:r['sha256'] for n,r in incoming['files'].items() if n not in deferred},deferred=sorted(deferred)))
            return result
    finally:
        for _,tmp,_ in staged:
            if tmp is not None:tmp.unlink(missing_ok=True)

def main():
    op,state,*rest=sys.argv[1:];state=Path(state)
    if op=='snapshot':
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX);print(json.dumps(snapshot(state)))
    elif op=='baseline':Path(rest[0]).write_text(json.dumps(snapshot(state)))
    elif op=='install':print(json.dumps(install(state,json.load(sys.stdin),json.loads(Path(rest[0]).read_text()))))
    elif op=='exchange':
        path=state/'state-generation.json'
        previous=json.loads(path.read_text()).get('received_hashes',{}) if path.exists() else {}
        print(json.dumps(exchange(snapshot(state),json.load(sys.stdin),previous)))
    elif op=='receive':
        value=json.load(sys.stdin);print(json.dumps(install(state,value['incoming'],value['baseline'])))
    elif op=='revision':print(pr_revision(snapshot(state),rest[0]))
    elif op=='escalation-revision':print(escalation_revision(state,rest[0]))

def exchange(local,remote,previous=None):
    # cmdlink runs on the worker: remote is the central khalidWorks state.
    # Guidance and claim/fairness stamps have that single writer, including on
    # the first pull after migrating from tar (no received_hashes exists yet).
    # Only worker evidence/counters need two-way conflict detection.
    previous=previous or {};pull={};push={};deleted=[]
    for name,row in remote['files'].items():
        ours=local['files'].get(name);prior=previous.get(name)
        if ours and ours['sha256']!=row['sha256']:
            if ours['sha256']==prior:pull[name]=row
            elif not two_way(name):pull[name]=row
            elif row['sha256']==prior:push[name]=ours
            else:raise ValueError('conflicting state revisions; preserve both: '+name)
        else:pull[name]=row
    for name,row in local['files'].items():
        if name not in remote['files'] and previous.get(name)==row['sha256']:
            deleted.append(name);continue
        if name not in remote['files'] and two_way(name):push[name]=row
    return dict(pull=dict(version=1,files=pull,deleted=deleted,revision=revision(pull)),push=dict(version=1,files=push,revision=revision(push)))

if __name__=='__main__':main()
