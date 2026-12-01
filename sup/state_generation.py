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
import base64,fcntl,hashlib,json,math,os,re,stat,subprocess,sys,tempfile,uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from state_generation_parts import policy as _state_policy, custody as _state_custody

EXCLUDED={'load-level','watchdog','.last-clean','.last-deep-clean','host-capacity','claims','priority-queue','dedicated-queue','merged','current','main-baseline.json','sknana-log.txt','gh-status.txt','sync-result.json','state-generation.json'}
EXCLUDED.update({'claim-outcomes.sqlite3','claim-outcomes.sqlite3-journal',
    'claim-outcomes.sqlite3-wal','claim-outcomes.sqlite3-shm'})
# These are observations/artifacts of this host, not shared PR records. In
# particular isolation contains large, actively written proxy/command traces.
EXCLUDED.update({'pr-creations','isolation','gh','gate-logs','git-config-guards','owner-telegram',
    'sknana-working.txt','sknana-working.json','host-deps-sknana.txt'})
def two_way(name):
    return _state_policy.two_way(globals(), name)

def central_epoch(name):
    return _state_policy.central_epoch(globals(), name)

def central_replica(name):
    return _state_policy.central_replica(globals(), name)

def selected(name):
    return _state_policy.selected(globals(), name)

def sha(raw):
    return _state_policy.sha(globals(), raw)

def evidence_pr(name):
    return _state_policy.evidence_pr(globals(), name)

def evidence_names(pr):
    return _state_policy.evidence_names(globals(), pr)

def retained_owner_hold(state,pr,files):
    """Reviewed repair12 B4 Round 3 migration of the explicitly held #1726.

    The historical hold predates .owner-hold markers and the worker sidecar.
    Pin its exact inventories AND central incident/epoch, never infer approval
    from arbitrary escalations. This source policy grants generic transport
    verification only; it neither chooses evidence nor releases PR custody.
    Removing this reviewed policy (or changing any bound input) revokes it.
    """
    if pr!='1726':return None
    central={'evidence-1726.md':'5c8529dd828f0f96595964d00820fa8a2adc449338ba9d5e2ef2d191a559b592',
             'evidence-1726.md.identity.json':'1e8220d9b3f401d8d886ccaff94d66e36348077057445302b4510bda9d712f3a'}
    guards={'ESCALATE-1726':'0692ce1e7ed214c69d6dbae8181ad3ec4e6861aaffce7418f67a3698ab82d490',
            'pr-lifecycle-1726.json':'28731246fcca9d79f78c122947c3b394cad887bc911d033bfcde839fa30bda7c'}
    if any(files.get(n,{}).get('sha256')!=h for n,h in central.items()):return None
    for name,digest in guards.items():
        path=checked_member(state,state/name,'retained owner hold')
        if not path.is_file() or sha(path.read_bytes())!=digest:return None
    worker={'evidence-1726.md':'14fe90a1f54f038adfce998ea5aa8a58203f3db02bb678fe3a9233eede119a53',
            'evidence-1726.md.identity.json':None}
    policy=dict(approval='repair12/b4/prompt-u1r3.md: explicitly owner-held PR 1726',guards=guards,
                central_hashes=central,worker_hashes=worker)
    return dict(version=1,pr=pr,basis='central-owner-hold',hold_sha256=sha(json.dumps(policy,sort_keys=True).encode()),
                central_hashes=central,worker_hashes=worker)

def custody(state,files,host):
    return _state_custody.custody(globals(), state, files, host)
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
def bound_evidence(record, pr, claim, head, central_leases=()):
    return _state_policy.bound_evidence(globals(), record, pr, claim, head, central_leases)

def sync_stage(path):
    with path.open('rb') as stream:os.fsync(stream.fileno())
def revision(files):
    return _state_policy.revision(globals(), files)

def authoritative(name, pr):
    return _state_policy.authoritative(globals(), name, pr)

def snapshot(state,host=None,*,claim_locked=False):
    state=state_root(state)
    journal=checked_member(state,state/'.state-install.json','state install journal')
    if journal.exists() or journal.is_symlink():
        raise ValueError('state installation pending recovery')
    files={}
    tuple_hashes={}
    db_path=state/'evidence'/'index.sqlite3'
    evidence_rows=[]
    if db_path.exists():
        from primary_evidence_parts.evidence import snapshot_transfer,validate_tuple_member
        raw,evidence_rows,digest,tuple_hashes,tuple_rows=snapshot_transfer(state,claim_locked)
        files['evidence/index.sqlite3']=dict(data=base64.b64encode(raw).decode(),sha256=digest)
    for parent,dirs,names in os.walk(state,followlinks=False):
        dirs[:]=[n for n in dirs if selected((Path(parent)/n).relative_to(state)) and not (Path(parent)/n).is_symlink()]
        for filename in names:
            path=Path(parent)/filename;name=path.relative_to(state).as_posix()
            if (not selected(name) or name == 'evidence/index.sqlite3'
                    or name.startswith('evidence/index.sqlite3-')):
                continue
            if name.startswith('evidence/') and name not in tuple_hashes:
                continue
            try:
                before=path.lstat()
                if not stat.S_ISREG(before.st_mode):continue
                raw=path.read_bytes();after=path.lstat()
            except FileNotFoundError as exc:raise ValueError('source state disappeared during snapshot: '+name) from exc
            if (before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('source state changed during snapshot: '+name)
            files[name]=dict(data=base64.b64encode(raw).decode(),sha256=sha(raw))
            if name in tuple_hashes and files[name]['sha256']!=tuple_hashes[name]:
                raise ValueError('indexed evidence tuple incomplete or stale')
            if name in tuple_hashes:
                validate_tuple_member(name,raw,tuple_rows[name])
    if not set(tuple_hashes) <= files.keys():
        raise ValueError('indexed evidence tuple incomplete or stale')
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
    from repair_projection import snapshot as counter_snapshot
    counters=counter_snapshot(state,host,files)
    return dict(version=1,files=files,authority=authority,revision=revision(files),host=host,custody=custody(state,files,host),**counters)
def terminal_authority(record, pr=None):
    return _state_policy.terminal_authority(globals(), record, pr)

def pr_revision(record, pr):
    files=dict(record['files'],**record.get('authority',{}))
    database=files.get('evidence/index.sqlite3')
    if database:
        from primary_evidence_parts.evidence import project_index
        raw=base64.b64decode(database['data'],validate=True)
        _,digest=project_index(raw,pr,tempfile.gettempdir())
        files['evidence/index.sqlite3']=dict(database,sha256=digest)
    return _state_policy.pr_revision(globals(),dict(record,files=files,authority={}),pr)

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

def transfer_receipt(state):
    path=checked_member(state,state/'state-generation.json','state receipt')
    return json.loads(path.read_text()) if path.exists() else {}

def conflict_alerts(state):
    for pattern in ('ALERTS-state-evidence-*.json','ALERTS-state-record-*.json'):
        for path in sorted(state.glob(pattern)):
            checked_member(state,path,'conflict alert')
            row=json.loads(path.read_text())
            names=row.get('names',list(evidence_names(str(row['pr']))) if 'pr' in row else [])
            if not names or any(not selected(n) for n in names):raise ValueError('invalid conflict alert members')
            yield path,row,names

def preserve_versions(state,folder,versions,allowed,packed=False):
    """Retain content-addressed copies with the same member guards as install."""
    if packed:
        # A central replica batch uses the existing wire inventory encoding and
        # atomic JSON writer: one durable blob, even for thousands of stamps.
        # No files are extracted; every name and content hash is still checked.
        for version,files in versions.items():
            if version not in ('local','remote') or any(n not in allowed for n in files):raise ValueError('invalid conflict inventory')
            for name,row in files.items():
                raw=base64.b64decode(row['data'],validate=True)
                if name=='evidence/index.sqlite3':
                    from primary_evidence_parts.evidence import member_digest
                    digest=member_digest(name,raw,state)
                else:
                    digest=sha(raw)
                if digest != row['sha256']:
                    raise ValueError('conflict backup hash differs: ' + name)
        value=dict(version=1,versions=versions)
        path=checked_member(state,state/'.state-conflicts'/folder/(sha(json.dumps(value,sort_keys=True).encode())+'.json'),'conflict backup')
        from pr_lifecycle import save
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists() and json.loads(path.read_text())!=value:raise ValueError('conflict backup differs')
        save(path,value,durable=True)
        directory=os.open(path.parent.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(directory)
        finally:os.close(directory)
        return
    for version,files in versions.items():
        if version not in ('local','remote'):raise ValueError('invalid conflict version')
        if any(n not in allowed for n in files):raise ValueError('invalid conflict member')
        backup=state/'.state-conflicts'/folder/revision(files)/version
        for name,row in files.items():
            raw=base64.b64decode(row['data'],validate=True)
            if name=='evidence/index.sqlite3':
                from primary_evidence_parts.evidence import member_digest
                digest=member_digest(name,raw,state)
            else:
                digest=sha(raw)
            if digest != row['sha256']:
                raise ValueError('conflict backup hash differs: ' + name)
            path=checked_member(state,backup/name,'conflict backup')
            path.parent.mkdir(parents=True,exist_ok=True)
            if path.exists() and path.read_bytes()!=raw:raise ValueError('conflict backup differs')
            if not path.exists():
                with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as stream:
                    stream.write(raw);stream.flush();os.fsync(stream.fileno())

def install(state,incoming,baseline,exact_pr=None,*,worker_output=None):
    state=state_root(state);staged=[]
    if worker_output is None:worker_output=baseline.get('host')=='khalidWorks'
    if not isinstance(incoming,dict) or incoming.get('version')!=1 or not isinstance(incoming.get('files'),dict):raise ValueError('invalid state manifest')
    scoped=terminal_authority(incoming,exact_pr) if exact_pr is not None else set()
    previous_scoped=terminal_authority(baseline,exact_pr) if exact_pr is not None else set()
    def allowed(name,deleting=False):
        if exact_pr is None:return selected(name)
        if name in (previous_scoped if deleting else scoped):return True
        # Same authority as pr_revision(snapshot), including excluded source
        # controls, but never host-local escalations or arbitrary excluded paths.
        return (authoritative(name,exact_pr) and (selected(name) or name in ('focus-only.txt','no-light-gate-codes') or
            bool(re.fullmatch(r'(?:github-ci-only|owner-approved-github)-'+re.escape(str(exact_pr)),name))))
    if exact_pr is not None:
        baseline=dict(baseline,files=dict(baseline['files'],**baseline.get('authority',{})))
    for name in incoming.get('equal_hashes',{}):
        if not allowed(name):raise ValueError('unsafe equality member: '+name)
    # Revision can be recomputed by a caller staging a new snapshot; bytes and
    # individual hashes are always verified, independent of metadata clocks.
    try:
        database_payload=None
        database_row=incoming['files'].get('evidence/index.sqlite3')
        indexed_tuples={}
        indexed_rows={}
        if database_row is not None:
            from primary_evidence_parts.evidence import prepare_index_transfer
            database_payload,indexed_tuples,indexed_rows=prepare_index_transfer(database_row,state)
            if not set(indexed_tuples) <= incoming['files'].keys():
                raise ValueError('indexed evidence tuple incomplete or stale')
        for name,row in incoming['files'].items():
            indexed_tuple = name in indexed_tuples
            is_evidence_member = name.startswith('evidence/')
            is_database = name == 'evidence/index.sqlite3'
            if not allowed(name) or (is_evidence_member and not is_database and not indexed_tuple):
                raise ValueError('unsafe state member: '+name)
            raw=base64.b64decode(row['data'],validate=True)
            if name=='evidence/index.sqlite3':
                checked_member(state,state/name,'state destination')
                staged.append((name,None,state/name))
                continue
            if sha(raw) != row['sha256']:
                raise ValueError('state content hash differs: ' + name)
            if indexed_tuple and row['sha256'] != indexed_tuples[name]:
                raise ValueError('state content hash differs: ' + name)
            if indexed_tuple:
                from primary_evidence_parts.evidence import validate_tuple_member
                validate_tuple_member(name,raw,indexed_rows[name])
            path=state/name
            checked_member(state,path,'state destination')
            # Revalidate these too under the mutex, but do not fsync/replace
            # thousands of identical lastclaim records on every periodic pull.
            if row['sha256']==baseline['files'].get(name,{}).get('sha256'):
                staged.append((name,None,path));continue
            from pr_lifecycle import ensure_durable_directory
            ensure_durable_directory(state,path.parent)
            fd,tmp=tempfile.mkstemp(prefix='.state-stage-',dir=path.parent)
            staged.append((name,Path(tmp),path))
            with os.fdopen(fd,'wb') as stream:stream.write(raw)
        # Retain the durability barrier before installation, but let the disk
        # flush a batch of small records together instead of serial barriers.
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(sync_stage,(tmp for _,tmp,_ in staged if tmp is not None)))
        with checked_member(state,state/'.claimlock.mutex','state mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            from pr_lifecycle import recover_install_set
            recover_install_set(state)
            current = snapshot(state, baseline.get('host'), claim_locked=True)
            deferred = set()
            resolved = set()
            conflict_expected = {}
            from repair_projection import preflight,installed,quarantinable,authority as counter_authority
            preflight(state,incoming,current,worker_output=worker_output)
            previous=transfer_receipt(state)
            for name in incoming.get('equal_hashes',{}):
                checked_member(state,state/name,'state equality')
            from pr_lifecycle import save
            for pr,conflict in incoming.get('evidence_conflicts',{}).items():
                if not re.fullmatch('[0-9]+',pr):raise ValueError('invalid evidence conflict PR')
                names=evidence_names(pr)
                conflict_expected.update({n:conflict['versions']['remote'].get(n,{}).get('sha256') for n in names})
                # Preserve both complete versions before any canonical replacement.
                preserve_versions(state,'evidence-'+pr,conflict['versions'],names)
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
                pin=current.get('custody',{}).get(pr,{}).get('expected_quarantine')
                if pin is None:pin=central.get('expected_quarantine')
                if pin is None and central.get('owner_hold') and not central.get('hold_blocked'):
                    pin=dict(version=1,pr=pr,basis='central-owner-hold',hold_sha256=central['owner_hold'],
                             worker_hashes={n:conflict['versions']['local'].get(n,{}).get('sha256') for n in names},
                             central_hashes={n:conflict['versions']['remote'].get(n,{}).get('sha256') for n in names})
                active=(status=='quarantined' and not raced and not central.get('hold_blocked') and
                        isinstance(pin,dict) and pin.get('hold_sha256')==central.get('owner_hold') and
                        all(pin.get(key)=={n:conflict['versions'][side].get(n,{}).get('sha256') for n in names}
                            for key,side in (('worker_hashes','local'),('central_hashes','remote'))) and
                        (baseline.get('host')!='khalidWorks' or current.get('custody',{}).get(pr)==central))
                alert=dict(version=1,pr=int(pr),status=status,reason=reason,backup='.state-conflicts/evidence-'+pr,
                           expected_quarantine=pin,expected_active=active)
                save(checked_member(state,state/('ALERTS-state-evidence-'+pr+'.json'),'evidence alert'),alert)
                print('STATE-EVIDENCE '+status+': PR #'+pr+' '+reason+'; preserved '+alert['backup'],file=sys.stderr)
            for name,conflict in incoming.get('record_conflicts',{}).items():
                if not selected(name) or not (two_way(name) or quarantinable(name)):raise ValueError('invalid two-way conflict member')
                if name in incoming['files'] or name in incoming.get('deleted',[]):raise ValueError('quarantined record in install set')
                preserve_versions(state,'record-'+sha(name.encode()),conflict['versions'],(name,))
                conflict_expected[name]=conflict['versions']['remote'].get(name,{}).get('sha256')
                deferred.add(name)
                alert=dict(version=1,status='quarantined',names=[name],reason='two-way record has no proven common revision/epoch; exact central repair required')
                save(checked_member(state,state/('ALERTS-state-record-'+sha(name.encode())+'.json'),'record alert'),alert)
                print('STATE-RECORD quarantined: '+name+'; '+alert['reason'],file=sys.stderr)
            if exact_pr is not None:current=dict(current,files=dict(current['files'],**current.get('authority',{})))
            def owned(name):
                # A local (including legacy) custody marker cannot veto a
                # central epoch update. Keep conflict checks and revision hashes
                # for these records, and custody protection for worker output.
                if central_replica(name) or counter_authority(incoming,name):return False
                if exact_pr is not None:return (state/('claimlock-'+str(exact_pr))).exists() or (state/('working-'+str(exact_pr))).exists()
                match=re.search(r'(?:evidence|repair-notes|guidance|fixcount|owner-continue|lastclaim|last-block|pr-lifecycle|publication)-([0-9]+)',name)
                return bool(match and ((state/('claimlock-'+match[1])).exists() or (state/('working-'+match[1])).exists()))
            for name,_,path in staged:
                if name in deferred:continue
                if name in resolved:continue
                if (current['files'].get(name,{}).get('sha256')==baseline['files'].get(name,{}).get('sha256')==incoming['files'][name]['sha256']):continue
                if owned(name):deferred.add(name);continue
                if current['files'].get(name)!=baseline['files'].get(name):raise ValueError('destination revision changed during transfer: '+name)
            for name in incoming.get('deleted',[]):
                if not isinstance(name,str) or not allowed(name,True):raise ValueError('invalid state deletion: '+str(name))
                if isinstance(name,str) and owned(name):deferred.add(name);continue
                if not isinstance(name,str) or not allowed(name,True) or current['files'].get(name)!=baseline['files'].get(name):raise ValueError('invalid/conflicting state deletion: '+str(name))
                checked_member(state,state/name,'state deletion')
                # Central absence still wins, but never discard a locally changed
                # two-way record without a durable content-addressed copy.
                row=current['files'].get(name)
                if two_way(name) and row and row['sha256']!=previous.get('received_hashes',{}).get(name):
                    preserve_versions(state,'deleted-'+sha(name.encode()),dict(local={name:row},remote={}),[name])
            retained_tuples = _state_policy.IndexTransfer.reconcile_install(
                globals(), current, incoming, deferred,
            )
            # Retain every losing central replica before any replacement/unlink.
            # Backup/alert failures and destination races still fail closed.
            replicas=[(name,incoming['files'][name]) for name,_,_ in staged if name not in deferred and (central_replica(name) or counter_authority(incoming,name))]
            replicas.extend((name,None) for name in incoming.get('deleted',[]) if name not in deferred and (central_replica(name) or counter_authority(incoming,name)))
            replicas={n:r for n,r in replicas if current['files'].get(n) and current['files'][n]!=r}
            if replicas:
                names=sorted(replicas);key=sha('\0'.join(names).encode());folder='authority-'+key
                losing={n:current['files'][n] for n in names};winning={n:r for n,r in replicas.items() if r}
                preserve_versions(state,folder,dict(local=losing,remote=winning),names,packed=True)
                alert=dict(version=1,status='resolved',names=names,authority='khalidWorks',
                           reason='central-owned replicas replaced by central content or absence; losing bytes preserved',
                           backup='.state-conflicts/'+folder,losing_hashes={n:r['sha256'] for n,r in losing.items()},
                           authority_hashes={n:r['sha256'] if r else None for n,r in replicas.items()})
                save(checked_member(state,state/('ALERTS-state-record-'+key+'.json'),'record alert'),alert,durable=True)
                label=', '.join(names) if len(names)<=16 else str(len(names))+' central replica records'
                print('STATE-AUTHORITY resolved: '+label+'; '+alert['reason']+'; '+alert['backup'],file=sys.stderr)
            install_members={}
            if database_payload is not None and 'evidence/index.sqlite3' not in deferred:
                from primary_evidence_parts.evidence import merged_index_payload
                local_db=state/'evidence'/'index.sqlite3'
                install_members['evidence/index.sqlite3']=merged_index_payload(
                    local_db,database_payload,state)
            for name,tmp,path in staged:
                if name not in deferred and tmp is not None:install_members[name]=tmp.read_bytes()
            for name in incoming.get('deleted',[]):
                if name not in deferred and name not in retained_tuples:
                    install_members[name]=None
            if install_members:
                from pr_lifecycle import install_set
                install_set(state,install_members)
            installed(state,incoming,deferred)
            changed = database_payload is not None and 'evidence/index.sqlite3' not in deferred
            changed = changed or any(
                tmp is not None and name not in deferred for name, tmp, _ in staged
            )
            changed = changed or any(name not in deferred for name in incoming.get('deleted', []))
            result=snapshot(state,claim_locked=True) if changed else current
            observed=dict(result['files'],**result.get('authority',{}))
            # For an unresolved conflict this is the observed central version,
            # not a chosen winner. Its names remain deferred on BOTH receivers.
            expected=dict(conflict_expected,**{n:r['sha256'] for n,r in incoming['files'].items()})
            expected.update({n:None for n in incoming.get('deleted',[]) if n not in retained_tuples})
            # Equality is a peer observation, rechecked against our baseline and
            # current bytes. A stale observation cannot resolve an alert.
            for name,digest in incoming.get('equal_hashes',{}).items():
                if not allowed(name):raise ValueError('unsafe equality member: '+name)
                if (baseline['files'].get(name,{}).get('sha256')==digest and
                        observed.get(name,{}).get('sha256')==digest):expected[name]=digest
            acknowledged={n for n,digest in expected.items() if n not in deferred and observed.get(n,{}).get('sha256')==digest}
            for path,alert,names in conflict_alerts(state):
                if alert.get('status')=='quarantined' and set(names)<=acknowledged:
                    alert.update(status='resolved',reason='verified matching authority installation or peer equality')
                    save(path,alert)
            pending=(set(previous.get('deferred',[]))-acknowledged)|deferred
            received=dict(previous.get('received_hashes',{}))
            # None is an acknowledged central absence. Retain it across restarts
            # so a deleted two-way record cannot later be resurrected.
            received.update({n:expected[n] for n in acknowledged})
            receipt=dict(version=1,attempt=uuid.uuid4().hex,revision=revision(incoming['files']),installed_revision=result['revision'],
                         received_hashes=received,deferred=sorted(pending),
                         pending_deletions=sorted(
                             (set(previous.get('pending_deletions', []))
                              | set(incoming.get('deleted', [])))
                             - acknowledged - retained_tuples
                         ),
                         expected_hashes=expected,installed_hashes=dict({n:r['sha256'] for n,r in observed.items()},
                             **{n:observed.get(n,{}).get('sha256') for n in expected}))
            if exact_pr is not None and previous.get('peer'):
                updates={n:expected[n] for n in acknowledged}
                receipt['peer']=dict(previous['peer'],deferred=[n for n in previous['peer'].get('deferred',[]) if n not in acknowledged],
                    expected_hashes=dict(previous['peer'].get('expected_hashes',{}),**updates),
                    installed_hashes=dict(previous['peer'].get('installed_hashes',{}),**updates))
            save(checked_member(state,state/'state-generation.json','state receipt'),receipt)
            return dict(result,reconciliation=receipt)
    finally:
        for _,tmp,_ in staged:
            if tmp is not None:tmp.unlink(missing_ok=True)

def main():
    op,state,*rest=sys.argv[1:];state=Path(state)
    if op=='snapshot':
        state=state_root(state)
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            from pr_lifecycle import recover_install_set
            recover_install_set(state)
            print(json.dumps(snapshot(state,rest[0] if rest else None,claim_locked=True)))
    elif op=='baseline':
        state=state_root(state)
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            from pr_lifecycle import recover_install_set
            recover_install_set(state)
            Path(rest[0]).write_text(json.dumps(snapshot(state,rest[1] if len(rest)>1 else None,claim_locked=True)))
    elif op=='install':print(json.dumps(install(state,json.load(sys.stdin),json.loads(Path(rest[0]).read_text()))))
    elif op=='exchange':
        state=state_root(state)
        remote=json.load(sys.stdin)
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            from pr_lifecycle import recover_install_set
            recover_install_set(state)
            history=transfer_receipt(state)
            previous=history.get('received_hashes',{})
            # Old receipts retained deferred names but dropped their hashes and
            # deletion intent. Their current central absence still revokes the
            # replica; never bootstrap it as a new worker-only publication.
            retained=set(history.get('pending_deletions',[]))|set(history.get('deferred',[]))
            previous=dict(previous,**{n:previous.get(n) for n in retained})
            local=snapshot(state,rest[0] if rest else None,claim_locked=True)
        print(json.dumps(exchange(local,remote,previous,current_heads(local,remote))))
    elif op=='receive':
        value=json.load(sys.stdin);print(json.dumps(install(state,value['incoming'],value['baseline'],worker_output=True)))
    elif op=='revision':
        # Read-only and lock-free: callers may already hold the claim mutex.
        # Central recovery runs through mutex-held snapshot/receive/baseline ops.
        print(pr_revision(snapshot(state),rest[0]))
    elif op=='escalation-revision':print(escalation_revision(state,rest[0]))

def exchange(local,remote,previous=None,heads=None):
    # cmdlink runs on the worker: remote is the central khalidWorks state.
    # Guidance and claim/fairness stamps have that single writer, including on
    # the first pull after migrating from tar (no received_hashes exists yet).
    # Only worker evidence/counters need two-way conflict detection.
    previous=previous or {};pull={};push={};deleted=[];conflicts={};records={};handled=set()
    equal = {
        name: row['sha256'] for name, row in local['files'].items()
        if row == remote['files'].get(name) or (
            name == 'evidence/index.sqlite3'
            and row['sha256'] == remote['files'].get(name, {}).get('sha256'))
    }
    equal.update({n:None for n in previous if selected(n) and n not in local['files'] and n not in remote['files']})
    for pr in {evidence_pr(n) for n in local['files']|remote['files']}-{None}:
        names=evidence_names(pr)
        ours={n:local['files'][n] for n in names if n in local['files']}
        theirs={n:remote['files'][n] for n in names if n in remote['files']}
        if ours==theirs:continue
        claim=remote.get('custody',{}).get(pr,{}).get('claim')
        if not theirs and any(n in previous for n in names) and not claim:
            deleted.extend(n for n in names if n in ours);handled.update(names);continue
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
    from repair_projection import exchange as counter_exchange
    counter_names,projections=counter_exchange(local,remote,previous,pull,push,deleted,records)
    handled.update(counter_names)
    for name,row in remote['files'].items():
        if name in handled:continue
        ours=local['files'].get(name);prior=previous.get(name)
        if name=='evidence/index.sqlite3' and ours and ours['sha256']!=row['sha256']:
            pull[name]=row
            push[name]=ours
            continue
        if ours and ours['sha256']!=row['sha256']:
            if ours['sha256']==prior:pull[name]=row
            elif not two_way(name):pull[name]=row
            elif row['sha256']==prior:push[name]=ours
            else:records[name]=dict(versions=dict(local={name:ours},remote={name:row}))
        else:pull[name]=row
    for name,row in local['files'].items():
        if name in handled:continue
        if name not in remote['files'] and (not two_way(name) or name in previous):
            deleted.append(name);continue
        if name not in remote['files'] and two_way(name):push[name]=row
    _state_policy.IndexTransfer.complete_manifest(globals(), pull, remote, local)
    _state_policy.IndexTransfer.complete_manifest(globals(), push, local, remote)
    return dict(pull=dict(version=1,files=pull,deleted=deleted,revision=revision(pull),evidence_conflicts=conflicts,record_conflicts=records,equal_hashes=equal,counter_projections=projections),push=dict(version=1,files=push,revision=revision(push),evidence_conflicts=conflicts,record_conflicts=records,equal_hashes=equal))

if __name__=='__main__':main()
