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
    now=time.time() if now is None else now
    try:
        row=snapshot(path,now)
        return dict(row,fallback=False,status='observed',age_seconds=now-row['updated'],
                    reason_class='unknown-pressure' if 'unknown pressure' in row['reason'] else 'pressure-'+row['level'])
    except (OSError,ValueError,KeyError,TypeError) as error:
        age=None;last_reason=None;status='unavailable'
        try:
            rows={}
            for line in Path(path).read_text().splitlines():
                key,sep,value=line.partition('=')
                if not sep or key in rows:raise ValueError('malformed observation')
                rows[key]=value
            updated=int(rows['UPDATED'])
            if updated>now:status='future'
            elif updated>0:
                age=now-updated;status='stale' if age>300 else 'invalid'
            last_reason=rows.get('REASON')
        except (OSError,ValueError,KeyError,TypeError):pass
        return dict(level='red',slots=2,workers=2,fallback=True,status=status,
                    age_seconds=age,reason=str(error),last_reason=last_reason,
                    reason_class='snapshot-missing' if isinstance(error,FileNotFoundError) else
                                 'snapshot-unreadable' if isinstance(error,PermissionError) else 'snapshot-'+status)

def identity(row):
    """Health identity excludes numeric ages, measured loads and raw error text."""
    status=row.get('status','unknown')
    return ('status='+status+' level='+str(row.get('level','unknown'))+
            ' reason='+str(row.get('reason_class','observation-'+status))+
            (' stale>300s' if status=='stale' else ''))


def alerts(path,now=None):
    now=time.time() if now is None else now;row=decision(path,now);result={}
    if row['fallback']:
        result['governor-observation']=('WARN','governor observation unavailable; '+identity(row)+
            '; bounded recovery requires fresh governor capacity')
    from agreement_producer_parts.remedy_pressure import starvation
    try:result.update(starvation(Path(path).parent,now,observation=row))
    except (OSError,ValueError,KeyError,TypeError) as error:
        result['remedy-pressure-observation']=('WARN','remedy waiting observation unavailable: '+type(error).__name__)
    return result

if __name__=='__main__':
    row=decision(sys.argv[1]);print(row['level'],row['slots'],row['workers'])
