"""Recoverable claim authority installation with lossless unsealed diagnostics."""
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from pr_lifecycle import save, claim_mutex, InstallRecoveryRefused

MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
MAX_SNAPSHOT_RECORDS = 256


def digest(raw):return hashlib.sha256(raw).hexdigest()


def bounded_read(path, label):
    with open(path, 'rb') as stream:
        raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise ValueError(f'claim {label} exceeds MAX_SNAPSHOT_BYTES')
    return raw


def member(state,name,pr):
    allowed={f'evidence-{pr}.md',f'evidence-{pr}.md.identity.json',f'pending-squash-{pr}.json',
             f'pending-squash-{pr}.bundle',f'guidance-{pr}.md',f'repair-notes-{pr}.md',f'owner-continue-{pr}',
             f'fixcount-{pr}',f'pr-lifecycle-{pr}.json',f'counter-projections/{pr}.json',f'github-ci-only-{pr}','fix-round-limit',f'ESCALATE-{pr}'}
    if name not in allowed and not re.fullmatch(r'guidance-used-'+re.escape(pr)+r'-[^/]+\.md',name):
        raise ValueError('invalid snapshot state path')
    from state_generation import checked_member
    path=checked_member(state,state/name,'claim snapshot destination')
    if path.is_symlink() or (path.exists() and not stat.S_ISREG(path.stat().st_mode)):
        raise ValueError('nonregular snapshot destination')
    return path


def capture(path):
    try:
        raw=path.read_bytes();stamp=path.stat().st_mtime_ns
    except FileNotFoundError:return None
    return dict(data=base64.b64encode(raw).decode(),sha256=digest(raw),mtime_ns=stamp)


def decode(row):
    raw=base64.b64decode(row['data'],validate=True)
    if digest(raw)!=row['sha256'] or type(row['mtime_ns']) is not int:
        raise ValueError('state checksum/mtime mismatch')
    return raw


def reconcile_notes(old,incoming):
    """Unsealed diagnostics have two writers; central absence cannot revoke them."""
    if old is None:return incoming
    if incoming is None:return old
    local,remote=decode(old),decode(incoming)
    if remote in local:return old
    if local in remote:return incoming
    # Preserve both byte streams in the writer's existing diagnostic input.
    # This file never participates in primary-evidence or authority checks.
    raw=local+b'\n\n## Additional central repair diagnostics (unsealed)\n\n'+remote
    return dict(data=base64.b64encode(raw).decode(),sha256=digest(raw),
                mtime_ns=max(old['mtime_ns'],incoming['mtime_ns']))


def write_record(path,row):
    if row is None:path.unlink(missing_ok=True);return
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=decode(row);fd,tmp=tempfile.mkstemp(prefix='.claim-install-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.utime(tmp,ns=(row['mtime_ns'],row['mtime_ns']))
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)


def sync_dir(state):
    fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def recover(state,pr,journal):
    if journal.is_symlink():raise ValueError('symlink claim recovery journal')
    if not journal.exists():return
    row=json.loads(bounded_read(journal, 'recovery journal'))
    if row.get('version')!=1 or row.get('pr')!=pr:raise ValueError('invalid claim recovery journal')
    # Validate the whole recovery payload before restoring its first member.
    for name,value in row['before'].items():
        member(state,name,pr)
        if value is not None:decode(value)
    # Never discard the original bytes until every rollback member is durable.
    for name,value in row['before'].items():write_record(member(state,name,pr),value)
    sync_dir(state);journal.unlink();sync_dir(state)


def install(snapshot,state,pr):
    state=Path(state);pr=str(pr)
    if not re.fullmatch('[1-9][0-9]*',pr):raise ValueError('invalid PR')
    journal=state/f'.claim-install-{pr}.json'
    with claim_mutex(state):
        recover(state,pr,journal)
        obj=json.loads(bounded_read(snapshot, 'snapshot'));records=obj['records']
        if not isinstance(records, dict):raise ValueError('snapshot records must be an object')
        if len(records)>MAX_SNAPSHOT_RECORDS:raise ValueError('claim snapshot exceeds MAX_SNAPSHOT_RECORDS')
        if set(obj)!={'pr','records','sha256'} or obj['pr']!=pr or digest(json.dumps(records,sort_keys=True).encode())!=obj['sha256']:
            raise ValueError('snapshot revision mismatch')
        evidence=f'evidence-{pr}.md'
        if not records.get(evidence) or not decode(records[evidence]).strip():raise ValueError('required evidence missing')
        if evidence+'.identity.json' not in records:raise ValueError('missing evidence identity member')
        # Validate the entire payload and capture the complete previous batch
        # before mutating even the first destination.
        before={};updates={}
        for name,row in records.items():
            path=member(state,name,pr);old=capture(path)
            if row is None and name==f'ESCALATE-{pr}':continue
            if row is not None:
                raw=decode(row)
                if name==evidence and old and old['mtime_ns']>row['mtime_ns'] and decode(old)!=raw:
                    raise ValueError('newer local evidence not yet synchronized; reconcile first')
            if name==f'repair-notes-{pr}.md':row=reconcile_notes(old,row)
            before[name]=old;updates[name]=row
        from repair_projection import claim_preflight,claim_preserve,installed
        projection=claim_preflight(state,updates,before)
        claim_preserve(state,projection,before)
        journal_row=dict(version=1,pr=pr,before=before)
        if len(json.dumps(journal_row,sort_keys=True).encode())>MAX_SNAPSHOT_BYTES:
            raise ValueError('claim recovery journal exceeds MAX_SNAPSHOT_BYTES')
        save(journal,journal_row,durable=True)
        try:
            for name,row in updates.items():write_record(member(state,name,pr),row)
            sync_dir(state)
            installed(state,projection,set())
        except BaseException:
            recover(state,pr,journal)
            raise
        journal.unlink();sync_dir(state)


if __name__=='__main__':
    try:install(*sys.argv[1:])
    except InstallRecoveryRefused as error:
        print('authoritative snapshot not installed: '+str(error),file=sys.stderr);sys.exit(1)
    except (OSError,ValueError,KeyError,TypeError) as error:
        print('authoritative snapshot not installed: '+str(error),file=sys.stderr);sys.exit(1)
