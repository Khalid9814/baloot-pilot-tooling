"""Persistent per-resource flock excludes new consumers throughout retirement.

Lock inodes live outside retired resources and are never unlinked. Unknown tmp
ownership protects legacy resources. Process scans remain additional protection.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,hashlib,json,os,shutil,sys
from contextlib import contextmanager
from pathlib import Path

def lock_path(path):
    path=Path(path).absolute();directory=path.parent/'.resource-lifetimes';directory.mkdir(exist_ok=True,mode=0o700)
    return directory/(hashlib.sha256(str(path).encode()).hexdigest()+'.lock')
def owned(path):
    try:
        p=Path(path)/'.resource-owner.json'
        from task_close.source_profile import _read
        raw,_=_read(p,4096)
        row=json.loads(raw.decode('utf-8',errors='strict'))
        return row=={'version':1,'path':str(Path(path).absolute()),'uid':os.getuid()}
    except (ImportError,OSError,ValueError,UnicodeError,RecursionError):return False
@contextmanager
def lease(path,owner=False):
    path=Path(path)
    with lock_path(path).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_SH)
        if not path.is_dir() or path.is_symlink():raise ValueError('resource absent or symlinked')
        if owner:
            target=path/'.resource-owner.json'
            target.write_text(json.dumps(dict(version=1,path=str(path.absolute()),uid=os.getuid())))
        yield lock

def inherited_fds():
    result=[]
    for value in os.environ.get('PILOT_RESOURCE_FDS','').split(','):
        if not value:continue
        fd=int(value)
        # Only the exported resource exclusion handle may cross this boundary.
        target=os.readlink('/proc/self/fd/'+str(fd))
        if '/.resource-lifetimes/' not in target or not target.endswith('.lock'):raise ValueError('invalid resource lifetime descriptor')
        result.append(fd)
    return tuple(result)

def retire(path,eligible,require_owner=False,remove=None):
    path=Path(path)
    with lock_path(path).open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return False
        if path.is_symlink() or not path.is_dir() or path.stat().st_uid!=os.getuid():return False
        if require_owner and not owned(path):return False
        if not eligible(path):return False
        if remove: return remove(path)
        shutil.rmtree(path);return not path.exists()

def sweep(roots,age=7200):
    import time
    from reap import newest_mtime,used_paths,procs,under
    for root in roots:
        if not root.is_dir():continue
        for path in root.iterdir():
            if not (path.name.startswith(('gate-tmp-','npm-cache-')) or root.name=='baloot-pg'):continue
            def eligible(p):
                try:
                    refs=used_paths(procs())
                    return (not refs.blocks_foreign_target(p) and time.time()-newest_mtime(p)>=age and
                            not any(under(r,str(p)) for r in refs))
                except OSError:return False
            retire(path,eligible,require_owner=True)
if __name__=='__main__':
    if sys.argv[1]=='lock':print(lock_path(sys.argv[2]))
    elif sys.argv[1]=='retire':
        from reap import procs,used_paths,under
        path=Path(sys.argv[2])
        def eligible(p):
            refs=used_paths([row for row in procs() if row[0]!=os.getpid()])
            return not refs.blocks_foreign_target(p) and not any(under(r,str(p)) for r in refs)
        sys.exit(0 if retire(path,eligible,require_owner=True) else 1)
    elif sys.argv[1]=='sweep':sweep([Path('/tmp'),Path('/dev/shm'),Path('/dev/shm/baloot-pg')])
