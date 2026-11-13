"""Bounded exact-head log-publication grace, independent of prose headings."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,time
from pathlib import Path
from pr_lifecycle import save

def waiting(state,pr,head,status,now=None):
    now=time.time() if now is None else now
    if status.get('head')!=head or not isinstance(status.get('jobs'),list) or not status['jobs']:return False
    path=Path(state)/f'log-wait-{pr}-{head}.json'
    if all(r.get('available') is True for r in status['jobs']):path.unlink(missing_ok=True);return False
    if not path.exists():save(path,dict(started=now,head=head))
    row=json.loads(path.read_text());return row.get('head')==head and 0<=now-row['started']<600
if __name__=='__main__':
    import sys
    state,pr,head,path=sys.argv[1:]
    try:sys.exit(0 if waiting(state,int(pr),head,json.loads(Path(path).read_text())) else 1)
    except (OSError,ValueError,KeyError):sys.exit(1)
