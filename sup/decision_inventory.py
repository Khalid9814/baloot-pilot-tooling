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
OWNER_GRANT=re.compile(r'owner-(?:continue|approved-github)-[0-9]+')

def grant_proof(state,raw):
    """Describe verified local proof, never claim central freshness from hashes."""
    grant=json.loads(raw)
    if not isinstance(grant,dict):raise ValueError('JSON owner grant required')
    from plan_owner import Owner
    ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
    chain=Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    owner=Owner({},ledger.read_text,chain.read_text,state=state)
    digest=grant.get('evidence_sha256')
    if digest is None:digest=hashlib.sha256(owner.block(grant['evidence_url']).encode()).hexdigest()
    if grant.get('operation')=='continue':
        from owner_continuation import verify_grant
        pr=grant['pr'];current=int((Path(state)/f'fixcount-{pr}').read_text())
        limit=Path(state)/'fix-round-limit';cap=int(limit.read_text()) if limit.exists() else 5
        actual,_=verify_grant(state,pr,current,cap,ledger=ledger,chain=chain)
        if actual!=digest:raise ValueError('owner grant digest differs')
    else:
        # Unsupported marker formats are transported for diagnosis only. Their
        # direct approval consumers must establish their own positive contract.
        raise ValueError('owner grant operation proof unavailable')
    _,_,identity=owner.bind(grant['evidence_url'],digest)
    owner.unchanged(identity)
    return dict(status='local-evidence-verified',identity=identity)

def snapshot(state):
    state=Path(state);files={};authority={}
    for path in sorted(state.iterdir()):
        if not PATTERN.fullmatch(path.name):continue
        if path.is_symlink() or not path.is_file():raise ValueError('invalid decision file')
        raw=path.read_bytes();files[path.name]=base64.b64encode(raw).decode()
        if OWNER_GRANT.fullmatch(path.name):
            try:authority[path.name]=grant_proof(state,raw)
            except (OSError,ValueError,KeyError,TypeError,ImportError):
                authority[path.name]=dict(status='deferred-needs-owner-proof')
    return dict(version=2,generation=snapshot_digest(files,authority),files=files,authority=authority)
def reconcile(state,record):
    from pr_lifecycle import save
    state=Path(state);files=record['files']
    if record.get('version') not in (1,2) or not isinstance(files,dict) or any(not PATTERN.fullmatch(n) for n in files):raise ValueError('invalid decision inventory')
    authority=record.get('authority') if record['version']==2 else None
    if record['version']==2 and (not isinstance(authority,dict) or set(authority)!={n for n in files if OWNER_GRANT.fullmatch(n)}):raise ValueError('invalid owner proof inventory')
    if snapshot_digest(files,authority)!=record['generation']:raise ValueError('inventory generation differs')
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
def snapshot_digest(files,authority=None):
    value=files if authority is None else dict(version=2,files=files,authority=authority)
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
def verified(state,name):
    try:
        state=Path(state);record=json.loads((state/'decision-inventory.json').read_text());raw=(state/name).read_bytes()
        authority=record.get('authority') if record.get('version')==2 else None
        if OWNER_GRANT.fullmatch(name):
            # Neither a v1 byte-only receipt nor a copied v2 identity grants
            # authority: reverify against the independent local checkpoint.
            if not isinstance(authority,dict) or authority.get(name)!=grant_proof(state,raw):return False
        return (record.get('version') in (1,2) and not (state/name).is_symlink() and
                not (state/'decision-inventory.json').is_symlink() and
                record['generation']==snapshot_digest(record['files'],authority) and record['files'].get(name)==base64.b64encode(raw).decode())
    except (OSError,ValueError,KeyError,TypeError,ImportError):return False
if __name__=='__main__':
    op,state=sys.argv[1:3]
    if op=='snapshot':print(json.dumps(snapshot(state)))
    elif op=='publish':
        from pr_lifecycle import save
        save(Path(state)/'decision-inventory.json',json.load(sys.stdin))
    elif op=='reconcile':reconcile(state,json.load(sys.stdin))
    elif op=='verify':sys.exit(0 if verified(state,sys.argv[3]) else 1)
