"""Read a fresh atomic governor observation or use the same bounded fallback.

Observation errors only alert. Two prep slots / two vitest workers keep progress
possible; neither detector nor stale governor state can stop all preparation.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import math,re,time,sys
from pathlib import Path
LEVELS={'green':(5,4),'yellow':(3,3),'red':(2,2)}

def snapshot(path,now=None):
    now=time.time() if now is None else now;rows={}
    for line in Path(path).read_text().splitlines():
        key,sep,value=line.partition('=')
        if not sep or key in rows:raise ValueError('malformed governor snapshot')
        rows[key]=value
    level=rows['LEVEL'];slots=int(rows['SLOTS']);workers=int(rows['VITEST_WORKERS']);updated=int(rows['UPDATED']);since=int(rows['SINCE'])
    if (level not in LEVELS or (slots,workers)!=LEVELS[level] or not re.fullmatch('[0-9a-f]{32}',rows['GENERATION']) or
        not 0<since<=updated<=now or now-updated>300):raise ValueError('stale/future/incompatible governor observation')
    return dict(level=level,slots=slots,workers=workers,updated=updated,since=since,reason=rows.get('REASON',''))

def decision(path,now=None):
    try:return dict(snapshot(path,now),fallback=False)
    except (OSError,ValueError,KeyError,TypeError):return dict(level='red',slots=2,workers=2,fallback=True)

def alerts(path,now=None):
    try:snapshot(path,now);return {}
    except (OSError,ValueError,KeyError,TypeError) as error:return {'governor-observation':('WARN','governor observation unavailable; bounded fallback active: '+str(error))}

if __name__=='__main__':
    row=decision(sys.argv[1]);print(row['level'],row['slots'],row['workers'])
