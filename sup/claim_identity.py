"""Claim and working custody use the same positive death proof under claim mutex."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64, hashlib, json, math, shutil
from pathlib import Path
import psutil

def local_dead(saved):
    try:
        pid=saved['pid']
        if type(pid) is not int or pid<=0 or not saved['boot'] or type(saved['created']) not in (int,float) or not math.isfinite(saved['created']):return False
        try:created=psutil.Process(pid).create_time()
        except psutil.NoSuchProcess:return True
        return saved['boot']!=Path('/proc/sys/kernel/random/boot_id').read_text().strip() or saved['created']!=created
    except (OSError,KeyError,TypeError,ValueError,psutil.Error):return False

def dead(state,host,saved,local_host='khalidWorks'):
    if host==local_host:return local_dead(saved)
    if host!='sknana':return False
    from pr_lifecycle import remote_dead
    try:return remote_dead(json.loads((Path(state)/'sknana-working.json').read_text()),saved)
    except (OSError,ValueError):return False

def absent(pid):
    if type(pid) is not int or pid<=0:return False
    try:psutil.Process(pid);return False
    except psutil.NoSuchProcess:return True
    except psutil.Error:return False

def retire_dead(state,pr,local_host='khalidWorks'):
    """Caller holds .claimlock.mutex. Unknown records retain custody."""
    from pr_lifecycle import publication_retired
    state=Path(state);claim=state/f'claimlock-{pr}';working=state/f'working-{pr}'
    publication=state/f'publication-{pr}.json'
    if publication.is_symlink():return False
    if local_host=='sknana' and publication.exists():
        try:
            record=json.loads(publication.read_text())
            if publication.is_symlink() or record['host']!=local_host or not local_dead(record['identity']):return False
        except (OSError,ValueError,KeyError,TypeError):return False
    elif not publication_retired(state,pr):return False
    try:
        if claim.exists():
            host,pid=(claim/'holder').read_text().split()
            try:saved=json.loads((claim/'identity.json').read_text())
            except (OSError,ValueError):
                if host!=local_host or not absent(int(pid)):return False
                saved={}
            if host==local_host:
                if not absent(int(pid)) and (saved['pid']!=int(pid) or not dead(state,host,saved,local_host)):return False
            elif saved['pid']!=int(pid) or not dead(state,host,saved,local_host):return False
            # A replacement working owner cannot be retired by an earlier claim.
            if working.exists() and working.read_text().strip() not in (pid,json.dumps(saved)):return False
            shutil.rmtree(claim);working.unlink(missing_ok=True);return True
        if working.exists():
            value=json.loads(working.read_text())
            if type(value) is int:
                if not absent(value):return False
            elif not isinstance(value,dict) or not dead(state,value.get('host'),value,local_host):return False
            working.unlink();return True
        return True
    except (OSError,ValueError,KeyError,TypeError):return False


def custody_observation(state,pr):
    """Exact central observation; caller holds the writers' claim mutex."""
    from state_generation import checked_member
    state=Path(state);files={};present=[]
    for name in (f'claimlock-{pr}',f'working-{pr}'):
        path=checked_member(state,state/name,'custody marker')
        if not path.exists():continue
        present.append(name)
        members=sorted(path.rglob('*')) if path.is_dir() else [path]
        for member in members:
            member=checked_member(state,member,'custody metadata')
            if member.is_dir():continue
            if not member.is_file():raise ValueError('invalid custody metadata type')
            files[member.relative_to(state).as_posix()]=base64.b64encode(member.read_bytes()).decode()
    return dict(version=1,pr=str(pr),present=present,files=files,
                identity=hashlib.sha256(json.dumps(dict(present=present,files=files),sort_keys=True).encode()).hexdigest())


def reconcile_exact_custody(state,pr,central,local_host):
    """One bounded reconciliation per exact attempt, never age-based retirement."""
    state=Path(state);observed=custody_observation(state,pr)
    result=dict(observed=observed,central=central,local_host=local_host)
    if not observed['present']:return dict(result,status='none')
    result.update(retry_after_seconds=30,next_action='retry-exact-sync-with-fresh-central-custody')
    if (not isinstance(central,dict) or central.get('version')!=1 or central.get('pr')!=str(pr) or
            central.get('present')!=[] or central.get('files')!={}):
        return dict(result,status='central-active-or-unknown-custody')
    if local_host not in ('sknana','khalidWorks'):return dict(result,status='unknown-custody')
    backup=retire_observed(state,pr,observed,local_host)
    if backup is not None:return dict(result,status='retired-stale-custody',backup=backup)
    active=False
    try:
        claim=state/f'claimlock-{pr}';working=state/f'working-{pr}'
        if claim.exists():
            host,pid=(claim/'holder').read_text().split()
            saved=json.loads((claim/'identity.json').read_text())
            if host==local_host and saved['pid']==int(pid):
                process=psutil.Process(int(pid))
                active=(saved['boot']==Path('/proc/sys/kernel/random/boot_id').read_text().strip() and saved['created']==process.create_time())
        elif working.exists():
            value=json.loads(working.read_text())
            if type(value) is int:active=psutil.pid_exists(value)
            elif value.get('host')==local_host:
                process=psutil.Process(value['pid']);active=value['created']==process.create_time() and value['boot']==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except (OSError,ValueError,KeyError,TypeError,AttributeError,psutil.Error):pass
    return dict(result,status='active-custody' if active else 'unknown-custody')


def retire_observed(state,pr,observed,local_host='khalidWorks'):
    """Retain and retire only this positively dead identity, under claim mutex."""
    from pr_lifecycle import save
    from state_generation import checked_member
    state=Path(state)
    if custody_observation(state,pr)!=observed:raise ValueError('custody identity changed during reconciliation')
    claim=state/f'claimlock-{pr}'
    if (claim/'identity.json').exists():
        try:
            saved=json.loads((claim/'identity.json').read_bytes());_,pid=(claim/'holder').read_text().split()
            if saved.get('pid')!=int(pid):return None
        except (OSError,ValueError,TypeError,AttributeError):return None
    archive=checked_member(state,state/'.state-conflicts'/('custody-'+str(pr)+'-'+observed['identity']+'.json'),'custody retirement backup')
    archive.parent.mkdir(parents=True,exist_ok=True)
    if not archive.exists():save(archive,observed,durable=True)
    elif json.loads(archive.read_bytes())!=observed:raise ValueError('custody retirement backup differs')
    if retire_dead(state,pr,local_host=local_host):return str(archive.relative_to(state))
    return None
