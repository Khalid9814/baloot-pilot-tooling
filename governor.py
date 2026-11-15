#!/usr/bin/env python3
"""Per-host load governor. Up immediately, down after three calm observations.

Synthetic metrics require an explicit isolated --root. Importing this module is
side-effect free; decision() is shared by normal operation and fixture probes.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import datetime as dt
import json
import fcntl
import tempfile
import uuid
import math
import os
from pathlib import Path
import time

PRODUCTION=Path('/home/khalid/work/baloot-autopilot3')
LEVELS={'green':(5,4),'yellow':(3,3),'red':(2,2)}
ORDER=['green','yellow','red']
METRICS=('cpu10','cpu60','mem60','io60','load1')


def psi(res,kind):
    try:
        with open(f'/proc/pressure/{res}') as f:
            for line in f:
                if line.startswith(kind+' '):
                    values={k:float(v) for k,v in (p.split('=') for p in line.split()[1:4])}
                    if set(values)=={'avg10','avg60','avg300'} and all(math.isfinite(v) and 0<=v<=100 for v in values.values()):return values
    except (OSError,ValueError):pass
    return dict.fromkeys(('avg10','avg60','avg300'))


def metrics():
    cpu=psi('cpu','some');mem=psi('memory','some');io=psi('io','full')
    try:
        with open('/proc/loadavg') as f:load=float(f.read().split()[0])
    except (OSError,ValueError,IndexError):load=None
    return dict(cpu10=cpu['avg10'],cpu60=cpu['avg60'],mem60=mem['avg60'],io60=io['avg60'],load1=load)


def number(value):
    try:return type(value) in (int,float) and math.isfinite(value) and value>=0
    except OverflowError:return False


def valid_state(st,now):
    return (isinstance(st,dict) and st.get('level') in ORDER and
            type(st.get('calm')) is int and 0<=st['calm']<3 and
            number(st.get('since')) and st['since']<=now)


def decision(m,st,cores,now):
    """Return state/reasons/transition without performing I/O. Red still has slots."""
    unknown=[k for k in METRICS if not number(m.get(k)) or (k!='load1' and m[k]>100)]
    raw='green';reasons=[]
    if unknown:
        raw='red';reasons=['unknown pressure: '+','.join(unknown)]
    elif m['cpu60']>=40 or m['load1']>=2*cores or m['mem60']>=15 or m['io60']>=15:raw='red'
    elif m['cpu60']>=20 or m['load1']>=1.5*cores or m['mem60']>=5 or m['io60']>=5:raw='yellow'
    if raw!='green' and not unknown:reasons=[f'{k}={m[k]:.1f}' for k in ('cpu60','load1','mem60','io60')]
    invalid=not valid_state(st,now)
    if invalid:
        st={'level':'red','calm':0,'since':now};reasons.insert(0,'invalid state recovered')
    previous=st['level'];level=previous;calm=st['calm']
    if ORDER.index(raw)>ORDER.index(level):level,calm=raw,0
    elif ORDER.index(raw)<ORDER.index(level):
        calm+=1
        if calm>=3:level,calm=ORDER[ORDER.index(level)-1],0
    else:calm=0
    changed=invalid or level!=previous
    return dict(level=level,calm=calm,since=now if changed else st['since']),reasons,changed,previous


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--root',type=Path)
    ap.add_argument('--state',type=Path,help='explicit state directory within --root')
    args=ap.parse_args(argv);root=(args.root or PRODUCTION).resolve()
    if args.state is not None and args.root is None:ap.error('--state requires explicit --root')
    synthetic=os.environ.get('BALOOT_GOV_TEST')
    if synthetic and (args.root is None or root.is_relative_to(PRODUCTION.resolve())):
        ap.error('BALOOT_GOV_TEST requires an explicit isolated --root')
    selected=args.state if args.state is not None else Path('baloot-state')
    state=(selected if selected.is_absolute() else root/selected).absolute()
    if state.resolve()!=state or not state.is_relative_to(root):
        ap.error('governor state must be a non-symlink directory within explicit root')
    watch=state/'watchdog'
    outputs=[watch/'gov.json',state/'load-level',state/'.governor.lock',root/'baloot-log.txt']
    if any(not p.resolve().is_relative_to(root) or p.is_symlink() for p in outputs):
        ap.error('governor output escapes its isolated root or is symlinked')
    m=metrics()
    if synthetic:
        try:
            overrides=dict(p.split('=') for p in synthetic.split(','))
            if set(overrides)-set(METRICS):raise ValueError('unknown metric')
            m.update({k:float(v) for k,v in overrides.items()})
            if any(not number(m[k]) for k in overrides):raise ValueError('invalid metric')
        except ValueError as e:ap.error(str(e))
    watch.mkdir(parents=True,exist_ok=True)
    # Public timer/manual entrypoints share a stable lock through state read,
    # hysteresis decision and both publications. Never lock a replaced inode.
    with (state/'.governor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return publish(root,state,watch,m)


def atomic_write(path,text):
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name+'-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            f.write(text);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def publish(root,state,watch,m):
    sf=watch/'gov.json'
    try:
        with sf.open() as f:old=json.load(f)
    except (OSError,ValueError):old=None
    now=time.time();st,reasons,changed,previous=decision(m,old,os.cpu_count() or 16,now)
    level=st['level'];slots,workers=LEVELS[level];reason='; '.join(reasons) or 'calm'
    generation=uuid.uuid4().hex
    st.update(generation=generation,slots=slots,workers=workers,updated=now)
    # gov.json is writer-only hysteresis; runtime readers consume the complete
    # load-level snapshot, installed with one atomic replace after the decision.
    atomic_write(sf,json.dumps(st,allow_nan=False))
    atomic_write(state/'load-level',
        f"LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={int(now)}\nSINCE={int(st['since'])}\nGENERATION={generation}\nREASON='{reason}'\n")
    if changed:
        stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        with (root/'baloot-log.txt').open('a') as f:f.write(f'{stamp} [governor] load level {previous} -> {level} (slots {slots}, vitest workers {workers}; {reason})\n')
    print(f'level={level} slots={slots} workers={workers} {reason}')
    return 0


if __name__=='__main__':raise SystemExit(main())
