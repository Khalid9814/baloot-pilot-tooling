"""Durable sync outcome for every manual and periodic attempt."""
import json,math,re,sys,time
from pathlib import Path
from pr_lifecycle import save

def success(row,generation,revision=None,pr=None,now=None):
    now=time.time() if now is None else now
    return (isinstance(row,dict) and row.get('version')==1 and row.get('status')=='ok' and
        type(row.get('observed')) in (int,float) and math.isfinite(row['observed']) and 0<=now-row['observed']<=600 and
        row.get('code_generation')==generation and bool(re.fullmatch('[0-9a-f]{64}',generation or '')) and
        isinstance(row.get('state_revision'),str) and bool(re.fullmatch('[0-9a-f]{64}',row['state_revision'])) and
        (pr is None or row.get('pr_revisions',{}).get(str(pr))==revision))

def publish(state,status,generation,reason='',pr=None):
    from state_generation import snapshot,pr_revision
    if status!='ok':reason=reason.strip() or 'sync failed without a phase diagnostic'
    try:record=snapshot(state)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        if status=='ok':raise
        # A failed state read must not prevent recording the original failure.
        reason+='; failure snapshot unavailable: '+str(exc)
        record=dict(files={},revision='')
    import re
    prs={m[1] for n in record['files'] if (m:=re.search(r'(?:evidence|guidance|fixcount|owner-continue)-([0-9]+)',n))}
    if pr is not None:
        if not re.fullmatch('[1-9][0-9]*',str(pr)):raise ValueError('invalid requested PR snapshot')
        prs.add(str(pr))
    row=dict(version=1,status=status,observed=time.time(),code_generation=generation,state_revision=record['revision'],pr_revisions={pr:pr_revision(record,pr) for pr in prs},reason=reason)
    save(Path(state)/'sync-result.json',row);return row
if __name__=='__main__':
    if sys.argv[1]=='publish':print(json.dumps(publish(*sys.argv[2:])))
    elif sys.argv[1]=='verify':
        state=Path(sys.argv[2]);row=json.loads((state/'sync-result.json').read_text());generation=(state.parent.parent/'codex-tasks/.ap3-current.json')
        current=json.loads(generation.read_text())['generation'];print('SYNC-EXACT OK' if success(row,current,sys.argv[4],sys.argv[3]) else 'SYNC-EXACT REFUSED');sys.exit(0 if success(row,current,sys.argv[4],sys.argv[3]) else 1)
