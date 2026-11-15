"""Durable remedy pressure observations; governor remains the metrics authority."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

RECOVERY_INTERVAL = 60


def number(value, *, positive=False):
    try: valid=type(value) in (int,float) and math.isfinite(value) and (value>0 if positive else value>=0)
    except OverflowError: valid=False
    if not valid:raise ValueError('invalid remedy pressure number')
    return value


def load(path):
    try: value = json.loads(path.read_text())
    except FileNotFoundError: return {}
    if not isinstance(value, dict): raise ValueError('invalid remedy pressure state')
    if path.name=='plan-remedy-deferred.json':
        for since in value.values():number(since,positive=True)
    elif path.name=='plan-remedy-pressure.json':
        for row in value.values():
            if not isinstance(row,dict):raise ValueError('invalid remedy pressure row')
            for key in ('slice_id','remedy'):
                if key in row and not isinstance(row[key],str):raise ValueError('invalid remedy pressure label')
            if 'allowed' in row and type(row['allowed']) is not bool:raise ValueError('invalid remedy pressure allowance')
            for key in ('updated','deferred_age','starvation_seconds','first_deferred'):
                if key in row and not (key=='first_deferred' and row[key] is None):number(row[key])
            observation=row.get('observation',{})
            if not isinstance(observation,dict):raise ValueError('invalid remedy pressure observation')
            if observation.get('age_seconds') is not None:number(observation['age_seconds'])
    elif path.name=='plan-remedy-recovery.json' and 'attempted' in value:
        number(value['attempted'],positive=True)
    return value


def immediate(observation, remedy):
    return (not observation.get('fallback',False) and
            (observation['level']=='green' or (remedy=='DRY_RUN' and observation['level']=='yellow')))


def capacity(observation, remedy, age, delay):
    return immediate(observation,remedy) or (not observation.get('fallback',False) and
                                            observation['level']=='yellow' and age>=delay)


def waiting(state,key,now,blocked,write):
    number(now,positive=True)
    path=state/'plan-remedy-deferred.json';deferred=load(path);since=deferred.get(key)
    if since is not None and since>now:raise ValueError('future remedy defer time')
    if blocked and since is None:deferred[key]=since=now;write(path,deferred)
    return since,now-since if since is not None else 0


def allowed(state, remedy, sid, now, delay, write):
    from governor_snapshot import decision
    state=Path(state);observation=decision(state/'load-level',now);key=sid+':'+remedy
    number(delay);status=load(state/'plan-remedy-pressure.json')
    since,age=waiting(state,key,now,not immediate(observation,remedy),write)
    ready=capacity(observation,remedy,age,delay) or (observation.get('fallback',False) and age>=delay)
    status[key]=dict(slice_id=sid,remedy=remedy,updated=now,first_deferred=since,
                    deferred_age=age,starvation_seconds=delay,allowed=ready,observation=observation)
    write(state/'plan-remedy-pressure.json',status)
    return ready


def describe(state, sid, remedy):
    row = load(Path(state)/'plan-remedy-pressure.json').get(sid+':'+remedy, {})
    observation = row.get('observation', {})
    age = observation.get('age_seconds')
    return ('governor='+str(observation.get('status', observation.get('level', 'unknown')))+
            ' observation_age='+('unknown' if age is None else str(int(age)))+
            ' deferred_age='+str(int(row.get('deferred_age', 0)))+
            ' reason='+str(observation.get('reason', 'not recorded')))


def refresh_observation(root, state):
    """One short governor invocation; never run host load math in the scheduler."""
    root = Path(root).resolve(); state = Path(state).absolute()
    if not state.is_relative_to(root):
        # run-landed binds the same runtime inode both outside current and at
        # current/baloot-autopilot3/baloot-state. resolve() cannot identify a
        # bind mount: select the contained name only after inode identity.
        contained = root/'baloot-state'
        try:
            if contained.is_symlink() or not contained.is_dir() or not contained.samefile(state):
                return False
        except OSError: return False
        state = contained
    env = dict(os.environ); env.pop('BALOOT_GOV_TEST', None)
    result = subprocess.run([sys.executable, str(Path(root)/'governor.py'), '--root', str(root), '--state', str(state)],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    return result.returncode == 0


def recovery_capacity(root, state, sid, remedy, write, now=None):
    """Re-read current capacity under reservation before spending a worker attempt.

    An aged unknown observation authorizes a refresh only. Missing admission
    metadata never grants capacity. Both ordinary and recovery paths recheck
    the governor, because its independent timer does not share this reservation.
    """
    from governor_snapshot import decision
    now=time.time() if now is None else now;state=Path(state);key=sid+':'+remedy
    current=decision(state/'load-level',now)
    row=load(state/'plan-remedy-pressure.json').get(key)
    if not row:return False
    delay=row.get('starvation_seconds',3600)
    number(delay)
    authorized=row.get('allowed') is True
    def save(observation,at):
        since,age=waiting(state,key,at,not immediate(observation,remedy),write)
        ready=authorized and capacity(observation,remedy,age,delay)
        row.update(allowed=ready,observation=observation,updated=at,
                   first_deferred=since,deferred_age=age,starvation_seconds=delay)
        status=load(state/'plan-remedy-pressure.json');status[key]=row
        write(state/'plan-remedy-pressure.json',status)
        return ready
    since,age=waiting(state,key,now,not immediate(current,remedy),write)
    if not current['fallback']:return save(current,now)
    if not authorized or age<delay:return save(current,now)
    path=state/'plan-remedy-recovery.json';previous=load(path);last=previous.get('attempted')
    if type(last) in (int,float) and (last>now or now-last<RECOVERY_INTERVAL):return save(current,now)
    write(path,dict(attempted=now,status='refreshing',slice_id=sid,remedy=remedy))
    try:refreshed=refresh_observation(root,state)
    except (OSError,subprocess.SubprocessError):refreshed=False
    observed_at=time.time();current=decision(state/'load-level',observed_at)
    authorized=authorized and refreshed
    ready=save(current,observed_at)
    write(path,dict(attempted=now,status='qualified' if ready else 'held',
                    slice_id=sid,remedy=remedy,observation=current))
    return ready


def starvation(state, now, delay=3600, observation=None):
    """Use current governor policy, not a previous dispatch's cached allowance."""
    from governor_snapshot import decision,identity
    number(now,positive=True);number(delay)
    state=Path(state);deferred=load(state/'plan-remedy-deferred.json')
    status=load(state/'plan-remedy-pressure.json');waiting_rows=[]
    current=decision(state/'load-level',now) if observation is None else observation
    for key,since in deferred.items():
        if since>now:raise ValueError('future remedy defer time')
        row=status.get(key,{});remedy=row.get('remedy',key.partition(':')[2]);age=now-since
        if capacity(current,remedy,age,row.get('starvation_seconds',delay)):continue
        if age>=delay:waiting_rows.append((since,key))
    if not waiting_rows:return {}
    _,key=min(waiting_rows)
    return {'remedy-starvation':('WARN','oldest deferred remedy '+key+' wait>1h; '+identity(current))}
