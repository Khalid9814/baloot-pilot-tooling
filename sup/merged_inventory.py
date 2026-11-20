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
import fcntl,gzip,json,os,stat,tempfile,time,zlib
from datetime import datetime,timezone
from pathlib import Path

MAX_COMPRESSED_CACHE_BYTES=32*1024*1024
MAX_DECOMPRESSED_CACHE_BYTES=126_094_304
MAX_CACHE_ROWS=100000

class CacheLimitError(ValueError):pass

def _decode_cache(path):
    """Read one regular cache file without following links or unbounded expansion."""
    flags=os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_CLOEXEC',0)
    fd=os.open(path,flags)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_COMPRESSED_CACHE_BYTES:
            raise CacheLimitError('invalid or oversized compressed cache')
        decoder=zlib.decompressobj(16+zlib.MAX_WBITS);decoded=bytearray();consumed=0
        with os.fdopen(fd,'rb',closefd=False) as stream:
            while True:
                chunk=stream.read(min(64*1024,MAX_COMPRESSED_CACHE_BYTES+1-consumed))
                if not chunk:break
                consumed+=len(chunk)
                if consumed>MAX_COMPRESSED_CACHE_BYTES:raise CacheLimitError('oversized compressed cache')
                remaining=MAX_DECOMPRESSED_CACHE_BYTES+1-len(decoded)
                decoded.extend(decoder.decompress(chunk,remaining))
                if len(decoded)>MAX_DECOMPRESSED_CACHE_BYTES:raise CacheLimitError('oversized decoded cache')
                while decoder.unconsumed_tail:
                    remaining=MAX_DECOMPRESSED_CACHE_BYTES+1-len(decoded)
                    decoded.extend(decoder.decompress(decoder.unconsumed_tail,remaining))
                    if len(decoded)>MAX_DECOMPRESSED_CACHE_BYTES:raise CacheLimitError('oversized decoded cache')
            if not decoder.eof:raise EOFError('truncated gzip cache')
            if decoder.unused_data or stream.read(1):raise ValueError('trailing data after gzip cache')
        decoded.extend(decoder.flush(MAX_DECOMPRESSED_CACHE_BYTES+1-len(decoded)))
        if len(decoded)>MAX_DECOMPRESSED_CACHE_BYTES:raise CacheLimitError('oversized decoded cache')
        value=json.loads(decoded)
        if not isinstance(value,dict) or not isinstance(value.get('rows'),list) or len(value['rows'])>MAX_CACHE_ROWS:
            raise CacheLimitError('invalid or oversized cache rows')
        validate(value['rows'])
        return value
    finally:os.close(fd)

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
            value=_decode_cache(candidate)
            if type(value['observed']) not in (int,float) or not 0<=value['observed']<=now:continue
            saved=value;break
        except (ValueError,OSError,KeyError,TypeError,EOFError,zlib.error,RecursionError):continue
    if saved and path==candidate and now-saved['observed']<300:return saved['rows']
    since=datetime.fromtimestamp(max(0,saved['observed']-1),timezone.utc).isoformat().replace('+00:00','Z') if saved else None
    delta=validate(fetch(since));rows={r['number']:r for r in saved['rows']} if saved else {}
    for row in delta:
        if row.get('merged_at'):rows[row['number']]=row
        else:rows.pop(row['number'],None)
    result=list(rows.values());raw=json.dumps(dict(observed=now,rows=result)).encode();payload=gzip.compress(raw)
    # Cache publication is optional. Contention cannot delay completion or new
    # work; an independently verified observation remains usable without cache.
    with (root/'.inventory.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return result
        if len(result)>MAX_CACHE_ROWS or len(raw)>MAX_DECOMPRESSED_CACHE_BYTES or len(payload)>MAX_COMPRESSED_CACHE_BYTES:
            for old in root.glob('*.json.gz'):old.unlink(missing_ok=True)
            return result
        if path.exists():
            try:
                current=_decode_cache(path)
                if now<current['observed']<=time.time():return current['rows']
            except (ValueError,OSError,KeyError,TypeError,EOFError,zlib.error,RecursionError):pass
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
