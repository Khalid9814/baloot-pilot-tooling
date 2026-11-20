"""Claim and working custody use the same positive death proof under claim mutex."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json, math, shutil
from pathlib import Path
import psutil

MAX_RUNTIME_JSON_BYTES = 1_048_576

def local_dead(saved):
    try:
        pid=saved['pid']
        if type(pid) is not int or pid<=0 or not saved['boot'] or type(saved['created']) not in (int,float) or not math.isfinite(saved['created']):return False
        try:created=psutil.Process(pid).create_time()
        except psutil.NoSuchProcess:return True
        return saved['boot']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip() or saved['created']!=created
    except (OSError,KeyError,TypeError,ValueError,psutil.Error):return False

def dead(state,host,saved):
    if host=='khalidWorks':return local_dead(saved)
    if host!='sknana':return False
    from pr_lifecycle import remote_dead
    from repair_lifecycle.records import read
    try:
        raw=read(Path(state)/'sknana-working.json',MAX_RUNTIME_JSON_BYTES,missing=None)
        if raw is None:return False
        return remote_dead(json.loads(raw.decode('utf-8')),saved)
    except (OSError,ValueError,UnicodeError,RecursionError):return False

def absent(pid):
    if type(pid) is not int or pid<=0:return False
    try:psutil.Process(pid);return False
    except psutil.NoSuchProcess:return True
    except psutil.Error:return False

def retire_dead(state,pr):
    """Caller holds .claimlock.mutex. Unknown records retain custody."""
    from pr_lifecycle import publication_retired
    state=Path(state);claim=state/f'claimlock-{pr}';working=state/f'working-{pr}'
    if not publication_retired(state,pr):return False
    try:
        if claim.exists():
            host,pid=(claim/'holder').read_text().split()
            try:saved=json.loads((claim/'identity.json').read_text())
            except (OSError,ValueError):
                if host!='khalidWorks' or not absent(int(pid)):return False
                saved={}
            if host=='khalidWorks':
                if not absent(int(pid)) and (saved['pid']!=int(pid) or not dead(state,host,saved)):return False
            elif saved['pid']!=int(pid) or not dead(state,host,saved):return False
            # A replacement working owner cannot be retired by an earlier claim.
            if working.exists() and working.read_text().strip() not in (pid,json.dumps(saved)):return False
            shutil.rmtree(claim);working.unlink(missing_ok=True);return True
        if working.exists():
            value=json.loads(working.read_text())
            if type(value) is int:
                if not absent(value):return False
            elif not isinstance(value,dict) or not dead(state,value.get('host'),value):return False
            working.unlink();return True
        return True
    except (OSError,ValueError,KeyError,TypeError):return False
