"""Bounded exact-head log-publication grace, independent of prose headings."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import errno,json,math,os,stat,time
from pathlib import Path
from pr_lifecycle import save

MAX_STATUS_BYTES=65536

class RecordError(ValueError):
    def __init__(self,kind,reason):
        self.kind=kind
        super().__init__(f'{kind} record {reason}')

def _read_record(path,kind):
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
    try:fd=os.open(path,flags)
    except OSError as error:
        if error.errno==errno.ELOOP or Path(path).is_symlink():
            raise RecordError(kind,'is a symlink') from error
        raise
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):raise RecordError(kind,'is not regular')
        if info.st_size>MAX_STATUS_BYTES:raise RecordError(kind,'too large')
        with os.fdopen(fd,'rb') as stream:
            fd=-1
            raw=stream.read(MAX_STATUS_BYTES+1)
        if len(raw)>MAX_STATUS_BYTES:raise RecordError(kind,'too large')
    finally:
        if fd>=0:os.close(fd)
    try:return json.loads(raw)
    except (UnicodeDecodeError,json.JSONDecodeError,RecursionError) as error:
        raise RecordError(kind,'malformed JSON') from error

def _status_shape(status):
    return (isinstance(status,dict) and isinstance(status.get('head'),str) and
            isinstance(status.get('jobs'),list) and bool(status['jobs']) and
            all(isinstance(job,dict) and isinstance(job.get('available'),bool) for job in status['jobs']))

def _receipt_shape(row,head):
    if (not isinstance(row,dict) or row.get('head')!=head or
        not isinstance(row.get('started'),(int,float)) or isinstance(row['started'],bool)):
        return False
    try:return math.isfinite(row['started'])
    except OverflowError:return False

def waiting(state,pr,head,status,now=None):
    now=time.time() if now is None else now
    if not _status_shape(status) or status['head']!=head:return False
    path=Path(state)/f'log-wait-{pr}-{head}.json'
    if all(job['available'] for job in status['jobs']):path.unlink(missing_ok=True);return False
    if not os.path.lexists(path):save(path,dict(started=now,head=head))
    row=_read_record(path,'receipt')
    if not _receipt_shape(row,head):raise RecordError('receipt','wrong shape')
    return 0<=now-row['started']<600

if __name__=='__main__':
    import sys
    state,pr,head,path=sys.argv[1:]
    try:
        status=_read_record(path,'status')
        if not _status_shape(status):raise RecordError('status','wrong shape')
        sys.exit(0 if waiting(state,int(pr),head,status) else 1)
    except RecordError as error:
        print(error,file=sys.stderr);sys.exit(1)
    except (OSError,ValueError,TypeError,OverflowError) as error:
        print(f'status record unavailable: {error}',file=sys.stderr);sys.exit(1)
