"""Bounded merged inventory; merge topology immutable, PR prose refreshed in 5 min.

The cursor overlaps by one second and uses GitHub updated ordering. A main
movement does not duplicate full history: reuse the newest complete inventory
and merge the update delta before publishing the new immutable cache key.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import fcntl,gzip,json,os,tempfile,time
from datetime import datetime,timezone
from pathlib import Path

def validate(rows):
    if not isinstance(rows,list):raise ValueError('merged inventory must be a list')
    seen=set()
    for r in rows:
        if (not isinstance(r,dict) or type(r.get('number')) is not int or r['number']<=0 or r['number'] in seen or
            not isinstance(r.get('title'),str) or not isinstance(r.get('base'),dict) or r['base'].get('ref')!='main' or
            not isinstance(r.get('body',''),(str,type(None))) or not isinstance(r.get('updated_at'),str)):
            raise ValueError('malformed merged inventory row')
        seen.add(r['number'])
    return rows

def inventory(root,head,fetch,now=None):
    now=time.time() if now is None else now;root=Path(root);root.mkdir(parents=True,exist_ok=True)
    import re
    if not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('invalid main head')
    # Readers consume only atomically completed files; they never wait on a
    # cache writer or own a lock across external API observations.
    def modified(path):
        try:return path.stat().st_mtime_ns
        except OSError:return -1
    path=root/('inventory-'+head+'.json.gz');saved=None
    candidates=([path] if path.exists() else [])+sorted(root.glob('inventory-*.json.gz'),key=modified,reverse=True)
    for candidate in dict.fromkeys(candidates):
        if candidate.is_symlink():continue
        try:
            value=json.loads(gzip.decompress(candidate.read_bytes()));validate(value['rows'])
            if type(value['observed']) not in (int,float) or not 0<=value['observed']<=now:continue
            saved=value;break
        except (ValueError,OSError,KeyError,TypeError):continue
    if saved and path==candidate and now-saved['observed']<300:return saved['rows']
    since=datetime.fromtimestamp(max(0,saved['observed']-1),timezone.utc).isoformat().replace('+00:00','Z') if saved else None
    delta=validate(fetch(since));rows={r['number']:r for r in saved['rows']} if saved else {}
    for row in delta:
        if row.get('merged_at'):rows[row['number']]=row
        else:rows.pop(row['number'],None)
    result=list(rows.values());payload=gzip.compress(json.dumps(dict(observed=now,rows=result)).encode())
    # Cache publication is optional. Contention cannot delay completion or new
    # work; an independently verified observation remains usable without cache.
    with (root/'.inventory.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return result
        if len(payload)>32*1024*1024:
            for old in root.glob('*.json.gz'):old.unlink(missing_ok=True)
            return result
        if path.exists():
            try:
                current=json.loads(gzip.decompress(path.read_bytes()));validate(current['rows'])
                if now<current['observed']<=time.time():return current['rows']
            except (ValueError,OSError,KeyError,TypeError):pass
        fd,tmp=tempfile.mkstemp(prefix='.inventory-',dir=root)
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(payload);stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
        prune(root,path)
        return result


def prune(root,current):
    """Caller holds the optional cache writer lock; bound all completed caches."""
    def modified(path):
        try:return path.stat().st_mtime_ns
        except OSError:return -1
    completed=list(root.glob('*.json.gz'))
    # Preserve publication order under the shared writer lock, even when two
    # atomic replacements have equal mtimes or the wall clock moves backwards.
    previous=max((modified(p) for p in completed if p!=current),default=-1)
    info=current.stat()
    if info.st_mtime_ns<=previous:
        try:
            os.utime(current,ns=(info.st_atime_ns,previous+1))
            if modified(current)<=previous:
                # Coarse filesystems can round away the nanosecond increment.
                os.utime(current,ns=(info.st_atime_ns,(previous//1_000_000_000+1)*1_000_000_000))
        except OSError:
            current.unlink(missing_ok=True);return
        if modified(current)<=previous:
            # An optional cache whose order cannot be persisted must not evict
            # earlier usable evidence. The caller still has its live response.
            current.unlink(missing_ok=True);return
    completed.sort(key=lambda p:(p==current,modified(p)),reverse=True)
    total=0
    for i,candidate in enumerate(completed):
        size=candidate.stat().st_size
        if candidate!=current and (i>=3 or total+size>32*1024*1024):candidate.unlink(missing_ok=True)
        else:total+=size
