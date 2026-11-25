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
    from repair_lifecycle.records import read
    state=Path(state);claim=state/f'claimlock-{pr}';working=state/f'working-{pr}'
    if not publication_retired(state,pr):return False
    try:
        if claim.exists():
            holder=read(claim/'holder',512)
            identity=read(claim/'identity.json',4096,missing=None)
            working_raw=read(working,MAX_RUNTIME_JSON_BYTES,missing=None)
            if holder is None:return False
            host,pid=holder.decode('utf-8').split();pid=int(pid)
            if identity is None:
                if host!='khalidWorks' or not absent(pid):return False
                saved={}
            else:
                saved=json.loads(identity.decode('utf-8'))
                if (not isinstance(saved,dict) or type(saved.get('pid')) is not int or saved['pid']<=0 or
                        not isinstance(saved.get('boot'),str) or not saved['boot'] or
                        type(saved.get('created')) not in (int,float) or not math.isfinite(saved['created'])):return False
            if host=='khalidWorks':
                if not absent(pid) and (saved['pid']!=pid or not dead(state,host,saved)):return False
            elif saved['pid']!=pid or not dead(state,host,saved):return False
            # A replacement working owner cannot be retired by an earlier claim.
            if working_raw is not None and working_raw.decode('utf-8').strip() not in (str(pid),json.dumps(saved)):return False
            shutil.rmtree(claim);working.unlink(missing_ok=True);return True
        working_raw=read(working,MAX_RUNTIME_JSON_BYTES,missing=None)
        if working_raw is not None:
            value=json.loads(working_raw.decode('utf-8'))
            if type(value) is int:
                if not absent(value):return False
            elif not isinstance(value,dict) or not dead(state,value.get('host'),value):return False
            working.unlink();return True
        return True
    except (OSError,ValueError,KeyError,TypeError,UnicodeError,RecursionError):return False

def held(state,pr):
    from repair_lifecycle.records import read
    lease=Path(state)/f'claimlock-{pr}'
    try:
        holder=read(lease/'holder',512)
        identity=read(lease/'identity.json',4096,missing=None)
        host,pid=holder.decode('utf-8').split()
        row=json.loads(identity.decode('utf-8'))
        keys=set(row) if isinstance(row,dict) else set()
        valid=keys in ({'pid','boot','created'},{'pid','boot','created','observed'})
        valid=valid and type(row.get('pid')) is int and row['pid']==int(pid) and row['pid']>0
        valid=valid and isinstance(row.get('boot'),str) and bool(row['boot'])
        valid=valid and type(row.get('created')) in (int,float) and math.isfinite(row['created'])
        valid=valid and ('observed' not in row or (type(row['observed']) in (int,float) and
                                                   math.isfinite(row['observed'])))
        return bool(valid and host in ('khalidWorks','sknana') and not dead(state,host,row))
    except (AttributeError,OSError,ValueError,KeyError,TypeError,UnicodeError,RecursionError):
        return False
