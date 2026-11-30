"""One-shot squash authority completes only after exact-result publication."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,json,os,sys,tempfile
from pathlib import Path
from pr_lifecycle import save
from repair_lifecycle.records import read

def prepare(state,pr,old,result,generation,branch,grant,bundle=None):
    path=Path(state)/f'pending-squash-{pr}.json'
    row=dict(pr=pr,old_head=old,result=result,generation=generation,branch=branch,grant=grant,phase='pending',bundle=bundle)
    if path.exists():
        raw=read(path,65536)
        if raw is None:
            raise FileNotFoundError(path)
        previous=json.loads(raw.decode('utf-8'))
        # Lease handoff may resume the exact retained result; it cannot create another squash.
        if any(previous.get(k)!=row[k] for k in ('old_head','result','branch','grant')):raise ValueError('different pending squash result')
        if previous['phase']=='published':raise ValueError('squash authority already completed')
        return previous
    save(path,row);return row

def complete(state,pr,remote,generation=None):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if generation and (state/f'claimlock-{pr}'/'generation').read_text().strip()!=generation:raise ValueError('stale squash completion lease')
        path=state/f'pending-squash-{pr}.json';row=json.loads(path.read_text())
        if row['result']!=remote:raise ValueError('squash publication unverified')
        row['phase']='published';save(path,row)
        grant=state/f'squash-{pr}'
        if grant.exists():grant.unlink()
        return row

def store(state,pr,old,result,generation,branch,grant,raw):
    import hashlib
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (state/f'claimlock-{pr}'/'generation').read_text().strip()!=generation:raise ValueError('stale pending squash lease')
        path=state/f'pending-squash-{pr}.bundle';digest=hashlib.sha256(raw).hexdigest()
        if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('pending bundle differs')
        fd,tmp=tempfile.mkstemp(dir=state,prefix='.pending-squash-')
        try:
            with os.fdopen(fd,'wb') as output:output.write(raw);output.flush();os.fsync(output.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        return prepare(state,pr,old,result,generation,branch,grant,dict(path=str(path),sha256=digest))
def stage(state,pr,generation,raw):
    import hashlib
    state=Path(state);digest=hashlib.sha256(raw).hexdigest()
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (state/f'claimlock-{pr}'/'generation').read_text().strip()!=generation:raise ValueError('stale squash staging lease')
        record=state/f'pending-squash-{pr}.json';path=state/f'pending-squash-{pr}.bundle'
        if record.exists() and json.loads(record.read_text()).get('phase')=='pending' and path.exists() and hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('different pending squash bundle')
        fd,tmp=tempfile.mkstemp(dir=state,prefix='.squash-stage-')
        try:
            with os.fdopen(fd,'wb') as output:output.write(raw);output.flush();os.fsync(output.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    return digest

if __name__=='__main__':
    op,state,pr,*args=sys.argv[1:];pr=int(pr)
    if op=='stage':print(stage(state,pr,args[0],sys.stdin.buffer.read()))
    elif op=='store':print(json.dumps(store(state,pr,*args,sys.stdin.buffer.read())))
    elif op=='complete':print(json.dumps(complete(state,pr,args[0],args[1])))
