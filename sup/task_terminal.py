"""Task-scoped terminal holds; revised packets need validated readmission."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib,json,fcntl
from pathlib import Path
from task_custody import code
from pr_lifecycle import save

def original(state,raw):
    from packet_retry import unpack
    return unpack(state,raw)[0]

def digest(raw):return hashlib.sha256(raw).hexdigest()
def hold(state,raw,reason,incident):
    raw=original(state,raw)
    sid=code(raw.decode());directory=Path(state)/'task-terminal';directory.mkdir(exist_ok=True)
    path=directory/(sid+'.json')
    row=json.loads(path.read_text()) if path.exists() else dict(task_code=sid,holds={},admitted=[])
    row['holds'][digest(raw)]=dict(reason=reason,incident=str(incident));save(path,row)

def problem(state,raw):
    raw=original(state,raw)
    sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json')
    if not path.exists():return None
    if path.is_symlink():return 'terminal task hold unreadable'
    row=json.loads(path.read_text());identity=digest(raw)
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
    sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json');row=json.loads(path.read_text())
    identity=digest(raw)
    if identity in row['holds'] or not validate(raw):raise ValueError('validated new packet revision required')
    before=json.dumps(row,sort_keys=True)
    if identity not in row['admitted']:row['admitted'].append(identity)
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if json.dumps(json.loads(path.read_text()),sort_keys=True)!=before:raise ValueError('terminal incident changed during revision validation')
        save(path,row)


def release_validated(state,packet):
    directory=Path(state)/'task-terminal'
    if not directory.is_dir():return
    raw=original(state,Path(packet).read_bytes());sid=code(raw.decode());path=directory/(sid+'.json')
    if not path.exists():return
    row=json.loads(path.read_text())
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
    raw=original(state,raw);sid=code(raw.decode());path=Path(state)/'task-terminal'/(sid+'.json');row=json.loads(path.read_text());identity=digest(raw)
    owner,subject,question=resolution_authority(state,raw,row['holds'][identity]);evidence=dict(evidence_url=reference)
    answer=owner.approved(subject,evidence)
    if answer['question']!=question:raise ValueError('owner resolution does not bind this packet and incident')
    evidence['evidence_sha256']=digest(answer['block'].encode())
    before=json.dumps(row,sort_keys=True)
    row.setdefault('resolutions',{})[identity]=evidence
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if json.dumps(json.loads(path.read_text()),sort_keys=True)!=before:raise ValueError('terminal incident changed during owner resolution')
        save(path,row)

if __name__=='__main__':
    import sys
    if sys.argv[1]=='resolve':resolve_owner(sys.argv[2],Path(sys.argv[3]).read_bytes(),sys.argv[4])
    else:release_validated(sys.argv[1],sys.argv[2])
