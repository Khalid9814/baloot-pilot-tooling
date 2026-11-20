"""Task-scoped terminal holds; revised packets need validated readmission."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,json,fcntl,os,stat
from pathlib import Path
from task_custody import code
from pr_lifecycle import save

def original(state,raw):
    from packet_retry import unpack
    return unpack(state,raw)[0]

def digest(raw):return hashlib.sha256(raw).hexdigest()

def _load(path):
    """Read one regular terminal record without following its leaf symlink."""
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):raise ValueError('regular terminal record required')
        chunks=[]
        while True:
            part=os.read(fd,65536)
            if not part:break
            chunks.append(part)
        raw=b''.join(chunks);row=json.loads(raw)
        if not isinstance(row,dict):raise ValueError('terminal record must be an object')
        return row,(info.st_dev,info.st_ino),digest(raw)
    finally:os.close(fd)

def _same(path,initial):
    row,identity,content=_load(path)
    if identity!=initial[1] or content!=initial[2]:
        raise ValueError('terminal incident changed during validation')
    return row

def hold(state,raw,reason,incident):
    raw=original(state,raw)
    sid=code(raw.decode());directory=Path(state)/'task-terminal';directory.mkdir(exist_ok=True)
    path=directory/(sid+'.json')
    try:row,_,_=_load(path)
    except FileNotFoundError:row=dict(task_code=sid,holds={},admitted=[])
    except (OSError,ValueError,json.JSONDecodeError) as exc:raise ValueError('terminal task hold unreadable') from exc
    row['holds'][digest(raw)]=dict(reason=reason,incident=str(incident));save(path,row)

def problem(state,raw):
    raw=original(state,raw)
    sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json')
    try:row,_,_=_load(path)
    except FileNotFoundError:return None
    except (OSError,ValueError,json.JSONDecodeError):return 'terminal task hold unreadable'
    identity=digest(raw)
    if identity in row['holds']:
        resolution=row.get('resolutions',{}).get(identity)
        if resolution:
            try:
                owner,subject,question=resolution_authority(state,raw,row['holds'][identity])
                answer=owner.approved(subject,resolution)
                if answer['question']==question:return None
            except (OSError,ValueError,KeyError,TypeError):pass
        return 'terminal task incident requires owner disposition or validated revised packet'
    if identity not in row['admitted']:return 'terminal task incident requires owner disposition or validated revised packet'
    return None

def release_revision(state,raw,validate):
    raw=original(state,raw)
    sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json')
    try:row,identity_before,content_before=_load(path)
    except (OSError,ValueError,json.JSONDecodeError) as exc:raise ValueError('terminal task hold unreadable') from exc
    initial=(row,identity_before,content_before)
    identity=digest(raw)
    if identity in row['holds'] or not validate(raw):raise ValueError('validated new packet revision required')
    before=json.dumps(row,sort_keys=True)
    if identity not in row['admitted']:row['admitted'].append(identity)
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=_same(path,initial)
        if json.dumps(current,sort_keys=True)!=before:raise ValueError('terminal incident changed during revision validation')
        save(path,row)


def release_validated(state,packet):
    directory=Path(state)/'task-terminal'
    if not directory.is_dir():return
    raw=original(state,Path(packet).read_bytes());sid=code(raw.decode());path=directory/(sid+'.json')
    try:row,_,_=_load(path)
    except FileNotFoundError:return
    except (OSError,ValueError,json.JSONDecodeError) as exc:raise ValueError('terminal task hold unreadable') from exc
    if digest(raw) in row['holds']:return # same bytes cannot resolve their own incident
    release_revision(state,raw,lambda _:True)

def resolution_authority(state,raw,incident):
    import os
    from plan_owner import Owner
    sid=code(raw.decode());subject='TASK-RESOLVE-'+sid
    binding=digest(json.dumps(dict(packet_sha256=digest(raw),incident=incident),sort_keys=True,separators=(',',':')).encode())
    question=f'{subject}: resume task {sid} packet sha256={digest(raw)} incident sha256={binding}?'
    ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
    chain=Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    return Owner(dict(slices=[dict(slice_id=subject,question_en=question)]),ledger.read_text,chain.read_text),subject,question

def resolve_owner(state,raw,reference):
    raw=original(state,raw);sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json')
    try:row,identity_before,content_before=_load(path)
    except (OSError,ValueError,json.JSONDecodeError) as exc:raise ValueError('terminal task hold unreadable') from exc
    initial=(row,identity_before,content_before);identity=digest(raw)
    owner,subject,question=resolution_authority(state,raw,row['holds'][identity]);evidence=dict(evidence_url=reference)
    answer=owner.approved(subject,evidence)
    if answer['question']!=question:raise ValueError('owner resolution does not bind this packet and incident')
    evidence['evidence_sha256']=digest(answer['block'].encode())
    before=json.dumps(row,sort_keys=True)
    row.setdefault('resolutions',{})[identity]=evidence
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        current=_same(path,initial)
        if json.dumps(current,sort_keys=True)!=before:raise ValueError('terminal incident changed during owner resolution')
        save(path,row)

if __name__=='__main__':
    import sys
    if sys.argv[1]=='resolve':resolve_owner(sys.argv[2],Path(sys.argv[3]).read_bytes(),sys.argv[4])
    else:release_validated(sys.argv[1],sys.argv[2])
