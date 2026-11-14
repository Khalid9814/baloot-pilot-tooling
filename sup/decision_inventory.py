"""Central decision inventory: hashes plus explicit absence, never mtime merging."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,fcntl,hashlib,json,os,re,sys,tempfile
from pathlib import Path
PATTERN=re.compile(r'(?:github-ci-only-(?:task-)?[A-Za-z0-9._-]+|squash-[0-9]+|owner-continue-[0-9]+|owner-approved-github-[0-9]+|packet-amendment-[0-9]+\.json|no-light-gate-codes|fix-round-limit|focus-only.txt|prep-first.txt)')
def snapshot(state):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return snapshot_locked(state)
def snapshot_locked(state):
    """Caller holds the stable decision-writer mutex for the entire inventory."""
    state=Path(state);files={}
    for path in sorted(state.iterdir()):
        if not PATTERN.fullmatch(path.name):continue
        if path.is_symlink() or not path.is_file():raise ValueError('invalid decision file')
        raw=path.read_bytes();files[path.name]=base64.b64encode(raw).decode()
    digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    return dict(version=1,generation=digest,files=files)
def reconcile(state,record):
    from pr_lifecycle import save
    state=Path(state);files=record['files']
    if record.get('version')!=1 or not isinstance(files,dict) or any(not PATTERN.fullmatch(n) for n in files):raise ValueError('invalid decision inventory')
    if snapshot_digest(files)!=record['generation']:raise ValueError('inventory generation differs')
    decoded={name:base64.b64decode(raw,validate=True) for name,raw in files.items()}
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        # Invalidate first: interruption never leaves a verified partial generation.
        (state/'decision-inventory.json').unlink(missing_ok=True)
        for path in state.iterdir():
            if PATTERN.fullmatch(path.name) and path.name not in files:path.unlink()
        for name,raw in decoded.items():
            fd,tmp=tempfile.mkstemp(dir=state,prefix='.decision-')
            try:
                with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
                os.replace(tmp,state/name)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        save(state/'decision-inventory.json',record)
def snapshot_digest(files):return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
def verified(state,name):
    try:
        state=Path(state);record=json.loads((state/'decision-inventory.json').read_text());raw=(state/name).read_bytes()
        return not (state/name).is_symlink() and record['generation']==snapshot_digest(record['files']) and record['files'].get(name)==base64.b64encode(raw).decode()
    except (OSError,ValueError,KeyError):return False
if __name__=='__main__':
    op,state=sys.argv[1:3]
    if op=='snapshot':print(json.dumps(snapshot(state)))
    elif op=='publish':
        from pr_lifecycle import save
        save(Path(state)/'decision-inventory.json',json.load(sys.stdin))
    elif op=='reconcile':reconcile(state,json.load(sys.stdin))
    elif op=='verify':sys.exit(0 if verified(state,sys.argv[3]) else 1)
