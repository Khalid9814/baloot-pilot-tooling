"""Durable sync outcome for every manual and periodic attempt."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,fcntl,hashlib,json,math,re,sys,time
from pathlib import Path
from pr_lifecycle import save

CLOCK_SKEW_SECONDS=120
MAX_AGE_SECONDS=600

def success(row,generation,revision=None,pr=None,now=None):
    now=time.time() if now is None else now
    return (isinstance(row,dict) and row.get('version')==1 and row.get('status')=='ok' and
        type(row.get('observed')) in (int,float) and math.isfinite(row['observed']) and -CLOCK_SKEW_SECONDS<=now-row['observed']<=MAX_AGE_SECONDS+CLOCK_SKEW_SECONDS and
        row.get('code_generation')==generation and bool(re.fullmatch('[0-9a-f]{64}',generation or '')) and
        isinstance(row.get('state_revision'),str) and bool(re.fullmatch('[0-9a-f]{64}',row['state_revision'])) and
        (pr is None or row.get('pr_revisions',{}).get(str(pr))==revision))

def authority_files(record,pr):
    from state_generation import authoritative
    return {n:r for n,r in dict(record['files'],**record.get('authority',{})).items() if authoritative(n,pr)}

def authority_code():
    import state_generation
    return hashlib.sha256(Path(state_generation.__file__).read_bytes()).hexdigest()

def check_exact_code(state,manifest,generation):
    pointer=Path(state).parent.parent/'codex-tasks/.ap3-current.json'
    installed=json.loads(pointer.read_text())['generation']
    if installed!=generation or manifest['code_generation']!=generation:
        raise ValueError('code generation mismatch: requested='+generation+' worker='+installed+' central='+manifest['code_generation'])
    if authority_code()!=manifest['authority_code']:
        raise ValueError('state_generation.py authority code mismatch: worker rules differ from central')

def export_exact(state,pr,requested_revision,generation):
    from code_generation import source_generation
    from state_generation import snapshot,pr_revision,revision
    current=source_generation(Path(state).parent.parent)['generation']
    if current!=generation:raise ValueError('central code generation mismatch: requested='+generation+' central='+current)
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        record=snapshot(state);actual=pr_revision(record,pr)
        if actual!=requested_revision:raise ValueError('central PR revision mismatch: requested='+requested_revision+' central='+actual)
        files=authority_files(record,pr)
        for name,row in files.items():
            if 'data' not in row:
                path=Path(state)/name
                if path.is_symlink():raise ValueError('symlink authority: '+name)
                raw=path.read_bytes()
                if hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('central authority changed: '+name)
                row['data']=base64.b64encode(raw).decode()
        return dict(version=1,files=files,revision=revision(files),pr=str(pr),requested_revision=requested_revision,
                    code_generation=generation,authority_code=authority_code())

def install_exact(state,manifest,pr,requested_revision,generation):
    from state_generation import snapshot,pr_revision,install
    check_exact_code(state,manifest,generation)
    if manifest['pr']!=str(pr) or manifest['requested_revision']!=requested_revision or pr_revision(manifest,pr)!=requested_revision:
        raise ValueError('invalid exact authority manifest for requested PR revision')
    baseline=snapshot(state)
    incoming=dict(manifest,deleted=sorted(set(authority_files(baseline,pr))-set(manifest['files'])))
    return install(state,incoming,baseline,exact_pr=pr)

def publish(state,status,generation,reason='',pr=None,requested_revision=None,requested_generation=None,manifest_path=None):
    from state_generation import snapshot,pr_revision
    if status!='ok':reason=reason.strip() or 'sync failed without a phase diagnostic'
    try:record=snapshot(state)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        if status=='ok':raise
        # A failed state read must not prevent recording the original failure.
        reason+='; failure snapshot unavailable: '+str(exc)
        record=dict(files={},revision='')
    if status=='ok' and requested_revision is not None:
        try:
            manifest=json.loads(Path(manifest_path).read_text())
            check_exact_code(state,manifest,requested_generation)
            if generation!=requested_generation:raise ValueError('receipt code generation mismatch')
            actual=pr_revision(record,pr)
            expected=authority_files(manifest,pr);observed=authority_files(record,pr)
            different=sorted(n for n in expected.keys()|observed.keys() if expected.get(n,{}).get('sha256')!=observed.get(n,{}).get('sha256'))
            if manifest['requested_revision']!=requested_revision or actual!=requested_revision or different:
                raise ValueError('worker PR revision mismatch: requested='+requested_revision+' worker='+actual+'; differing files: '+', '.join(different))
        except (OSError,ValueError,TypeError,KeyError) as exc:
            status='failed';reason=str(exc)
    import re
    prs={m[1] for n in record['files'] if (m:=re.search(r'(?:evidence|guidance|fixcount|owner-continue)-([0-9]+)',n))}
    if pr is not None:
        if not re.fullmatch('[1-9][0-9]*',str(pr)):raise ValueError('invalid requested PR snapshot')
        prs.add(str(pr))
    row=dict(version=1,status=status,observed=time.time(),code_generation=generation,state_revision=record['revision'],pr_revisions={pr:pr_revision(record,pr) for pr in prs},reason=reason)
    save(Path(state)/'sync-result.json',row);return row
if __name__=='__main__':
    if sys.argv[1]=='publish':
        row=publish(*sys.argv[2:]);print(json.dumps(row))
        if row['status']!='ok' and sys.argv[3]=='ok':print(row['reason'],file=sys.stderr);sys.exit(1)
    elif sys.argv[1]=='export-exact':print(json.dumps(export_exact(*sys.argv[2:])))
    elif sys.argv[1]=='install-exact':
        state,path,pr,requested_revision,generation=sys.argv[2:]
        install_exact(state,json.loads(Path(path).read_text()),pr,requested_revision,generation)
    elif sys.argv[1]=='verify':
        state=Path(sys.argv[2]);row=json.loads((state/'sync-result.json').read_text());generation=(state.parent.parent/'codex-tasks/.ap3-current.json')
        current=json.loads(generation.read_text())['generation'];print('SYNC-EXACT OK' if success(row,current,sys.argv[4],sys.argv[3]) else 'SYNC-EXACT REFUSED');sys.exit(0 if success(row,current,sys.argv[4],sys.argv[3]) else 1)
