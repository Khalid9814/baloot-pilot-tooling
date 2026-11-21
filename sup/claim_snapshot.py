"""Recoverable claim authority installation with lossless unsealed diagnostics."""
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
import secrets
from contextlib import contextmanager
from pr_lifecycle import save, claim_mutex, InstallRecoveryRefused

MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
MAX_SNAPSHOT_RECORDS = 256
_now_ns = time.time_ns
LEASE_TTL_NS = 120 * 1_000_000_000
LEASE_MAX_NS = 900 * 1_000_000_000
LEASE_FILE_MAX = 16 * 1024 * 1024
LEASE_TREE_MAX = 64 * 1024 * 1024


class LeaseRefused(ValueError):
    pass


def _refuse(message): raise LeaseRefused(message)


def _pr(pr):
    pr=str(pr)
    if not re.fullmatch(r'[1-9][0-9]*',pr): _refuse('lease request invalid')
    return pr


def _capture(state,pr):
    """Build a stable, PR-specific digest while the caller owns claim mutex."""
    state=Path(state); files={}
    try:
        import decision_inventory
        snap=decision_inventory.snapshot_locked(state)
        if (not isinstance(snap,dict) or type(snap.get('version')) is not int or snap['version']!=1 or
            not isinstance(snap.get('files'),dict)):
            _refuse('decision inventory unavailable')
        keep={f'github-ci-only-{pr}',f'github-ci-only-task-{pr}',f'squash-{pr}',
              f'owner-continue-{pr}',f'owner-approved-github-{pr}',f'packet-amendment-{pr}.json',
              'no-light-gate-codes','fix-round-limit','focus-only.txt','prep-first.txt'}
        for name,encoded in snap['files'].items():
            if name in keep:
                files[name]=base64.b64decode(encoded,validate=True)
    except LeaseRefused: raise
    except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
        raise LeaseRefused('decision inventory unavailable') from exc
    for name in (f'required-{pr}.txt',f'owner-scope-{pr}'):
        path=state/name
        if path.is_symlink(): _refuse('lease input invalid')
        try:
            st=path.lstat()
            if not stat.S_ISREG(st.st_mode): _refuse('lease input invalid')
            files[name]=path.read_bytes()
        except FileNotFoundError: files[name]=None
        except LeaseRefused: raise
        except OSError as exc: raise LeaseRefused('lease input unreadable') from exc
    amendment=f'packet-amendment-{pr}.json'
    if amendment in files:
        try:
            obj=json.loads(files[amendment])
            if not isinstance(obj,dict): _refuse('lease input invalid')
        except (ValueError,UnicodeDecodeError): _refuse('lease input invalid')
    for name in (f'required-{pr}.txt',f'owner-scope-{pr}'):
        raw=files[name]
        if raw is not None:
            try: text=raw.decode('utf-8')
            except UnicodeDecodeError: _refuse('lease input invalid')
            if name.startswith('required-') and any(
                    not line or '\t' not in line or not all(line.split('\t',1)) for line in text.splitlines()):
                _refuse('lease input invalid')
            if name.startswith('owner-scope-'):
                try: record=json.loads(text)
                except (ValueError,RecursionError): _refuse('lease input invalid')
                if not isinstance(record,dict): _refuse('lease input invalid')
    incidents=[]
    try:
        markers=sorted((state/name for name in os.listdir(state)
                        if name.startswith('ESCALATE-task-task-incident-')),
                       key=lambda path:path.name)
    except OSError as exc:
        raise LeaseRefused('lease input unreadable') from exc
    for marker in markers:
        if '.handled-' in marker.name: continue
        if marker.is_symlink() or not marker.is_file(): _refuse('lease input invalid')
        try: raw=marker.read_bytes()
        except OSError as exc: raise LeaseRefused('lease input unreadable') from exc
        try: fields=raw.decode('utf-8').split()
        except UnicodeDecodeError: _refuse('lease input invalid')
        if not fields or not re.fullmatch(r'pr=[1-9][0-9]*',fields[-1]): _refuse('lease input invalid')
        if fields[-1] != 'pr='+pr: continue
        root=state/marker.name[len('ESCALATE-task-'):]
        if root.is_symlink() or not root.is_dir(): _refuse('lease input invalid')
        tree=[]; total=0
        def walk_error(exc): raise LeaseRefused('lease input unreadable') from exc
        for base,dirs,names in os.walk(root,followlinks=False,onerror=walk_error):
            dirs.sort();names.sort()
            for child in list(dirs)+names:
                path=Path(base)/child; rel=path.relative_to(root).as_posix()
                try: st=path.lstat()
                except OSError as exc: raise LeaseRefused('lease input unreadable') from exc
                mode=stat.S_IMODE(st.st_mode)
                if stat.S_ISLNK(st.st_mode): _refuse('lease input invalid')
                if stat.S_ISDIR(st.st_mode): tree.append((rel,'dir',mode,b'')); continue
                if not stat.S_ISREG(st.st_mode): _refuse('lease input invalid')
                if st.st_size>LEASE_FILE_MAX: _refuse('lease recovery file too large')
                try: data=path.read_bytes()
                except OSError as exc: raise LeaseRefused('lease input unreadable') from exc
                total+=len(data)
                if total>LEASE_TREE_MAX: _refuse('lease recovery tree too large')
                tree.append((rel,'file',mode,data))
        incidents.append((marker.name,raw,tree))
    members=[]
    for name in sorted(set(files)|{f'required-{pr}.txt',f'owner-scope-{pr}',amendment}):
        raw=files.get(name)
        members.append((name,'absent',None) if raw is None else (name,'file',raw))
    members.append(('incidents','set',incidents))
    canonical=json.dumps(members,sort_keys=True,separators=(',',':'),default=lambda x:base64.b64encode(x).decode()).encode()
    return hashlib.sha256(canonical).hexdigest()


def _holder(state,pr,holder):
    keys={'host','pid','boot_id','start_time','claim_generation'}
    if not isinstance(holder,dict) or set(holder)!=keys: _refuse('wrong holder')
    from repair_lifecycle.records import lease_identity
    directory=Path(state)/f'claimlock-{pr}'
    try:
        if directory.is_symlink() or not directory.is_dir(): _refuse('wrong holder')
        gen=(directory/'generation').read_text().strip()
        if gen!=holder['claim_generation']: _refuse('wrong holder')
        if (directory/'holder').read_text().strip()!=f"{holder['host']} {holder['pid']}":
            _refuse('wrong holder')
        # Classify identity-file read/parse failures separately from claim-file failures.
        identity_path=directory/'identity.json'
        if identity_path.is_symlink(): _refuse('claim process identity is unavailable')
        try:
            identity=json.loads(identity_path.read_bytes())
        except (json.JSONDecodeError,ValueError,OSError,UnicodeDecodeError) as exc:
            raise LeaseRefused('claim process identity is unavailable') from exc
        if (not isinstance(identity,dict) or type(identity.get('pid')) is not int or
                not isinstance(identity.get('boot'),str) or not identity['boot'] or
                type(identity.get('created')) not in (int,float) or not math.isfinite(identity['created']) or
                identity['created']<=0):
            _refuse('claim process identity is unavailable')
        if (holder['host'] not in ('khalidWorks','sknana') or type(holder['pid']) is not int or
                holder['pid']<=0 or not isinstance(gen,str) or not re.fullmatch('[0-9a-f]{32}',gen)):
            _refuse('wrong holder')
        try:
            ident=lease_identity(state,pr,dict(host=holder['host'],pid=holder['pid'],generation=gen))
        except (ValueError,OSError) as exc:
            raise LeaseRefused('claim process identity is unavailable') from exc
        if ident['identity']['boot']!=holder['boot_id'] or ident['identity']['created']!=holder['start_time']:
            _refuse('wrong holder')
        return holder
    except LeaseRefused: raise
    except (ValueError,KeyError,TypeError,OSError) as exc:
        raise LeaseRefused('wrong holder') from exc


def _lease_path(state,pr): return Path(state)/f'.claim-lease-{pr}.json'

def _load_lease(state,pr):
    path=_lease_path(state,pr)
    try:
        info=path.lstat()
    except FileNotFoundError: return None
    except OSError as exc: raise LeaseRefused('lease corrupt') from exc
    if not stat.S_ISREG(info.st_mode): _refuse('lease corrupt')
    try:
        row=json.loads(path.read_bytes())
        fields={'version','pr','revision','holder','token_sha256','digest','issued_at_ns','expires_at_ns','max_expires_at_ns','last_server_time_ns'}
        if (not isinstance(row,dict) or set(row)!=fields or type(row.get('version')) is not int or row['version']!=1 or
            row.get('pr')!=pr or type(row.get('revision')) is not int or row['revision']<1 or
            any(type(row.get(key)) is not int for key in ('issued_at_ns','expires_at_ns','max_expires_at_ns','last_server_time_ns'))):
            _refuse('lease corrupt')
        holder=row.get('holder')
        if holder is not None and (not isinstance(holder,dict) or set(holder)!={'host','pid','boot_id','start_time','claim_generation'}):
            _refuse('lease corrupt')
        for key in ('token_sha256','digest'):
            value=row.get(key)
            if value is not None and (not isinstance(value,str) or not re.fullmatch('[0-9a-f]{64}',value)):
                _refuse('lease corrupt')
        if holder is None:
            if row['token_sha256'] is not None or row['digest'] is not None or row['expires_at_ns']!=0:
                _refuse('lease corrupt')
        elif (row['token_sha256'] is None or row['digest'] is None or
              not isinstance(holder.get('claim_generation'),str) or
              row['expires_at_ns']<row['issued_at_ns'] or row['max_expires_at_ns']<row['expires_at_ns']):
            _refuse('lease corrupt')
        return row
    except LeaseRefused: raise
    except (OSError,ValueError,TypeError): _refuse('lease corrupt')

def _store(state,pr,row):
    path=_lease_path(state,pr); path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name,dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(json.dumps(row,sort_keys=True,separators=(',',':')).encode());stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path);sync_dir(Path(state))
    finally: Path(tmp).unlink(missing_ok=True)

def _identity_match(state,pr,row,holder,token):
    directory=Path(state)/f'claimlock-{pr}'
    try:
        generation=(directory/'generation').read_text().strip()
        if generation!=row['holder']['claim_generation']: _refuse('lease superseded')
    except LeaseRefused: raise
    except (ValueError,OSError) as exc: raise LeaseRefused('wrong holder') from exc
    if (row is None or row.get('holder')!=holder or not isinstance(token,str) or
            hashlib.sha256(token.encode()).hexdigest()!=row.get('token_sha256')):
        _refuse('wrong holder')
    try:
        _holder(state,pr,holder)
    except LeaseRefused: raise
    except (ValueError,OSError) as exc: raise LeaseRefused('wrong holder') from exc

def _locked(state,pr,operation,holder,token=None):
    pr=_pr(pr); now=_now_ns(); row=_load_lease(state,pr)
    if not isinstance(holder,dict) or set(holder)!={'host','pid','boot_id','start_time','claim_generation'}:
        _refuse('wrong holder')
    if operation=='acquire':
        if row and row.get('holder') is not None and row.get('expires_at_ns',0)>now:
            try: generation=(Path(state)/f'claimlock-{pr}'/'generation').read_text().strip()
            except (ValueError,OSError) as exc: raise LeaseRefused('wrong holder') from exc
            if generation!=row['holder']['claim_generation']:
                _refuse('lease superseded')
            if row.get('holder')==holder:
                _holder(state,pr,holder)
                _refuse('lease already held')
        holder=_holder(state,pr,holder)
        current=_capture(state,pr)
        revision=(row or {}).get('revision',0)+1; token_out=secrets.token_hex(16)
        row=dict(version=1,pr=pr,revision=revision,holder=holder,token_sha256=hashlib.sha256(token_out.encode()).hexdigest(),digest=current,issued_at_ns=now,expires_at_ns=now+LEASE_TTL_NS,max_expires_at_ns=now+LEASE_MAX_NS,last_server_time_ns=now)
        _store(state,pr,row); return _result(row,token_out)
    if row is None or row.get('holder') is None: _refuse('wrong holder')
    _identity_match(state,pr,row,holder,token)
    if operation!='release' and now<row['last_server_time_ns']: _refuse('lease clock rolled back')
    if operation=='renew':
        current=_capture(state,pr)
        if row['digest']!=current: _refuse('lease digest mismatch')
        if now>=row['expires_at_ns'] or now>=row['max_expires_at_ns']: _refuse('lease expired')
        row['expires_at_ns']=min(now+LEASE_TTL_NS,row['max_expires_at_ns']);row['last_server_time_ns']=now;_store(state,pr,row)
        return _result(row,token)
    if operation=='validate':
        current=_capture(state,pr)
        if row['digest']!=current: _refuse('lease digest mismatch')
        if now>=row['expires_at_ns']: _refuse('lease expired')
        row['last_server_time_ns']=now;_store(state,pr,row);return _result(row,token)
    if operation=='release':
        row['holder']=None;row['token_sha256']=None;row['digest']=None;row['expires_at_ns']=0
        row['last_server_time_ns']=max(now,row['last_server_time_ns']);_store(state,pr,row)
        return dict(ok=True,revision=row['revision'],released=True)
    _refuse('lease request invalid')

def _result(row,token): return dict(ok=True,revision=row['revision'],digest=row['digest'],expires_at_ns=row['expires_at_ns'],holder=row['holder'],token=token)

def acquire_locked(state,pr,holder): return _locked(state,pr,'acquire',holder)
def renew_locked(state,pr,holder,token): return _locked(state,pr,'renew',holder,token)
def validate_locked(state,pr,holder,token): return _locked(state,pr,'validate',holder,token)
def release_locked(state,pr,holder,token): return _locked(state,pr,'release',holder,token)

def _public(operation,state,pr,holder,token=None):
    with claim_mutex(state): return _locked(state,pr,operation,holder,token)
def acquire(state,pr,holder): return _public('acquire',state,pr,holder)
def renew(state,pr,holder,token): return _public('renew',state,pr,holder,token)
def validate(state,pr,holder,token): return _public('validate',state,pr,holder,token)
def release(state,pr,holder,token): return _public('release',state,pr,holder,token)

@contextmanager
def _cli_mutex(state):
    deadline=time.monotonic()+30; path=Path(state)/'.claimlock.mutex';Path(state).mkdir(parents=True,exist_ok=True)
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    try:
        while True:
            try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline: _refuse('claim mutex busy')
                time.sleep(min(.05,max(0,deadline-time.monotonic())))
        try:
            from pr_lifecycle import recover_install_set
            recover_install_set(Path(state))
        except (InstallRecoveryRefused,ValueError,OSError) as exc: raise LeaseRefused('decision inventory unavailable') from exc
        yield
    finally: os.close(fd)

def _cli(argv):
    op=argv[1]
    try: req=json.load(sys.stdin)
    except (ValueError,UnicodeDecodeError,RecursionError): _refuse('lease request invalid')
    if not isinstance(req,dict): _refuse('lease request invalid')
    if 'time' in req: _refuse('client time refused')
    if req.get('op') not in (None,op): _refuse('lease request invalid')
    if req.get('op') is not None and set(req)-{'op','holder','token'}: _refuse('lease request invalid')
    required={'holder'} if op=='acquire' else {'holder','token'}
    if set(req) not in (required,required|{'op'}): _refuse('lease request invalid')
    holder=req.get('holder')
    if not isinstance(holder,dict) or set(holder)!={'host','pid','boot_id','start_time','claim_generation'}:
        _refuse('lease request invalid')
    if op!='acquire' and not isinstance(req.get('token'),str): _refuse('lease request invalid')
    if len(argv)!=4: _refuse('lease request invalid')
    with _cli_mutex(argv[2]): result=_locked(Path(argv[2]),argv[3],op,holder,req.get('token'))
    print(json.dumps(result,separators=(',',':')))


def digest(raw):return hashlib.sha256(raw).hexdigest()


def bounded_read(path, label):
    with open(path, 'rb') as stream:
        raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise ValueError(f'claim {label} exceeds MAX_SNAPSHOT_BYTES')
    return raw


def member(state,name,pr):
    allowed={f'evidence-{pr}.md',f'evidence-{pr}.md.identity.json',f'pending-squash-{pr}.json',
             f'pending-squash-{pr}.bundle',f'guidance-{pr}.md',f'repair-notes-{pr}.md',f'owner-continue-{pr}',
             f'fixcount-{pr}',f'pr-lifecycle-{pr}.json',f'counter-projections/{pr}.json',f'github-ci-only-{pr}','fix-round-limit',f'ESCALATE-{pr}'}
    if name not in allowed and not re.fullmatch(r'guidance-used-'+re.escape(pr)+r'-[^/]+\.md',name):
        raise ValueError('invalid snapshot state path')
    from state_generation import checked_member
    path=checked_member(state,state/name,'claim snapshot destination')
    if path.is_symlink() or (path.exists() and not stat.S_ISREG(path.stat().st_mode)):
        raise ValueError('nonregular snapshot destination')
    return path


def capture(path):
    try:
        raw=path.read_bytes();stamp=path.stat().st_mtime_ns
    except FileNotFoundError:return None
    return dict(data=base64.b64encode(raw).decode(),sha256=digest(raw),mtime_ns=stamp)


def decode(row):
    raw=base64.b64decode(row['data'],validate=True)
    if digest(raw)!=row['sha256'] or type(row['mtime_ns']) is not int:
        raise ValueError('state checksum/mtime mismatch')
    return raw


def reconcile_notes(old,incoming):
    """Unsealed diagnostics have two writers; central absence cannot revoke them."""
    if old is None:return incoming
    if incoming is None:return old
    local,remote=decode(old),decode(incoming)
    if remote in local:return old
    if local in remote:return incoming
    # Preserve both byte streams in the writer's existing diagnostic input.
    # This file never participates in primary-evidence or authority checks.
    raw=local+b'\n\n## Additional central repair diagnostics (unsealed)\n\n'+remote
    return dict(data=base64.b64encode(raw).decode(),sha256=digest(raw),
                mtime_ns=max(old['mtime_ns'],incoming['mtime_ns']))


def write_record(path,row):
    if row is None:path.unlink(missing_ok=True);return
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=decode(row);fd,tmp=tempfile.mkstemp(prefix='.claim-install-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.utime(tmp,ns=(row['mtime_ns'],row['mtime_ns']))
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)


def sync_dir(state):
    fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def recover(state,pr,journal):
    if journal.is_symlink():raise ValueError('symlink claim recovery journal')
    if not journal.exists():return
    row=json.loads(bounded_read(journal, 'recovery journal'))
    if row.get('version')!=1 or row.get('pr')!=pr:raise ValueError('invalid claim recovery journal')
    # Validate the whole recovery payload before restoring its first member.
    for name,value in row['before'].items():
        member(state,name,pr)
        if value is not None:decode(value)
    # Never discard the original bytes until every rollback member is durable.
    for name,value in row['before'].items():write_record(member(state,name,pr),value)
    sync_dir(state);journal.unlink();sync_dir(state)


def install(snapshot,state,pr):
    state=Path(state);pr=str(pr)
    if not re.fullmatch('[1-9][0-9]*',pr):raise ValueError('invalid PR')
    journal=state/f'.claim-install-{pr}.json'
    with claim_mutex(state):
        recover(state,pr,journal)
        obj=json.loads(bounded_read(snapshot, 'snapshot'));records=obj['records']
        if not isinstance(records, dict):raise ValueError('snapshot records must be an object')
        if len(records)>MAX_SNAPSHOT_RECORDS:raise ValueError('claim snapshot exceeds MAX_SNAPSHOT_RECORDS')
        if set(obj)!={'pr','records','sha256'} or obj['pr']!=pr or digest(json.dumps(records,sort_keys=True).encode())!=obj['sha256']:
            raise ValueError('snapshot revision mismatch')
        evidence=f'evidence-{pr}.md'
        if not records.get(evidence) or not decode(records[evidence]).strip():raise ValueError('required evidence missing')
        if evidence+'.identity.json' not in records:raise ValueError('missing evidence identity member')
        # Validate the entire payload and capture the complete previous batch
        # before mutating even the first destination.
        before={};updates={}
        for name,row in records.items():
            path=member(state,name,pr);old=capture(path)
            if row is None and name==f'ESCALATE-{pr}':continue
            if row is not None:
                raw=decode(row)
                if name==evidence and old and old['mtime_ns']>row['mtime_ns'] and decode(old)!=raw:
                    raise ValueError('newer local evidence not yet synchronized; reconcile first')
            if name==f'repair-notes-{pr}.md':row=reconcile_notes(old,row)
            before[name]=old;updates[name]=row
        from repair_projection import claim_preflight,claim_preserve,installed
        projection=claim_preflight(state,updates,before)
        claim_preserve(state,projection,before)
        journal_row=dict(version=1,pr=pr,before=before)
        if len(json.dumps(journal_row,sort_keys=True).encode())>MAX_SNAPSHOT_BYTES:
            raise ValueError('claim recovery journal exceeds MAX_SNAPSHOT_BYTES')
        save(journal,journal_row,durable=True)
        try:
            for name,row in updates.items():write_record(member(state,name,pr),row)
            sync_dir(state)
            installed(state,projection,set())
        except BaseException:
            recover(state,pr,journal)
            raise
        journal.unlink();sync_dir(state)


if __name__=='__main__':
    try:
        if any(arg in {'--now','--time'} or arg.startswith(('--now=','--time=')) for arg in sys.argv):
            _refuse('client time refused')
        if len(sys.argv)>1 and sys.argv[1] in {'acquire','renew','validate','release'}:
            if len(sys.argv)!=4: _refuse('lease request invalid')
            _cli(sys.argv)
        else: install(*sys.argv[1:])
    except LeaseRefused as error:
        print(str(error),file=sys.stderr);sys.exit(1)
    except InstallRecoveryRefused as error:
        print('authoritative snapshot not installed: '+str(error),file=sys.stderr);sys.exit(1)
    except (OSError,ValueError,KeyError,TypeError) as error:
        print('authoritative snapshot not installed: '+str(error),file=sys.stderr);sys.exit(1)
