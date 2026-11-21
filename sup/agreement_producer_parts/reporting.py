"""Bounded operational summaries and independent per-slice failure retention."""
import fcntl
import hashlib
import json
import os
import re
import stat
from pathlib import Path


MUTATION_CAP = 1024 * 1024


def _bounded_read(path):
    """Read one bounded regular-file snapshot without following its final link."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    fd = os.open(path, flags)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('not a regular file')
        chunks=[]
        remaining=MUTATION_CAP+1
        while remaining:
            chunk=os.read(fd,min(65536,remaining))
            if not chunk:break
            chunks.append(chunk);remaining-=len(chunk)
        raw=b''.join(chunks)
        if len(raw)>MUTATION_CAP:
            raise ValueError('over limit')
        return raw
    finally:
        os.close(fd)


def _record_for_cap(sid,error_type,reason):
    row=dict(slice_id=sid,error_type=error_type,reason=reason)
    if len(json.dumps(row,ensure_ascii=False,indent=2).encode())+1 <= MUTATION_CAP:
        return row
    marker=' [truncated]'
    low,high=0,len(reason)
    while low<high:
        middle=(low+high+1)//2
        candidate=dict(slice_id=sid,error_type=error_type,reason=reason[:middle]+marker)
        if len(json.dumps(candidate,ensure_ascii=False,indent=2).encode())+1<=MUTATION_CAP:low=middle
        else:high=middle-1
    row['reason']=reason[:low]+marker
    return row


def summaries(results):
    rows=[]
    for result in results:
        row={key:result[key] for key in ('slice_id','status','directory','signature','reused') if key in result}
        if result.get('reason'):
            reason=str(result['reason'])
            stable=stable_reason(reason)
            sid=result.get('slice_id','scheduler')
            path='agreement-producer-errors/'+hashlib.sha256(str(sid).encode()).hexdigest()+'.json'
            row.update(reason=stable[:500],reason_sha256=hashlib.sha256(stable.encode()).hexdigest(),details_path=path)
        rows.append(row)
    return rows


def publish_results(state, results, write):
    state=Path(state)
    with (state/'.agreement-producer-alert.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        _publish_results(state,results,write)


def _publish_results(state, results, write):
    path=state/'agreement-producer-alert.json'
    try:old=json.loads(path.read_text())
    except FileNotFoundError:old={}
    if not isinstance(old,dict):raise ValueError('producer health record must be one object')
    if old and 'failures' not in old and not isinstance(old.get('reason'),str):
        raise ValueError('legacy producer health reason is malformed')
    failures=old.get('failures',{})
    if (not isinstance(failures,dict) or any(not isinstance(sid,str) or not isinstance(row,dict)
            or not isinstance(row.get('status'),str)
            or not isinstance(row.get('diagnostic_reason',row.get('reason','')),str)
            for sid,row in failures.items())):
        raise ValueError('producer failure inventory is malformed')
    if old and 'failures' not in old:
        # Unknown historical errors are not cleared by an unrelated success.
        failures['legacy']=dict(status='unreconciled',reason=old.get('reason','unknown historical error'))
    for original in results:
        row=summaries([original])[0]
        sid=row.get('slice_id','scheduler')
        if row['status']=='agreed':failures.pop(sid,None)
        else:
            full_reason=str(original.get('reason',''))
            existing_ref=original.get('diagnostic_ref')
            if existing_ref is None:
                row['diagnostic_ref']=retain_diagnostic(state,sid,full_reason,write,
                    error_type=original.get('error_type','ProducerFailure'))
            else:
                row['diagnostic_ref']=verify_diagnostic_reference(state,sid,existing_ref)
            row['diagnostic_reason_sha256']=row['diagnostic_ref']['reason_sha256']
            failures[sid]=row
    if failures:
        semantic={sid:dict(status=row['status'],signature=row.get('signature'),
            reason_sha256=row.get('diagnostic_reason_sha256') or
                hashlib.sha256(stable_reason(row.get('diagnostic_reason',row.get('reason',''))).encode()).hexdigest())
            for sid,row in sorted(failures.items())}
        identity=hashlib.sha256(json.dumps(semantic,sort_keys=True).encode()).hexdigest()
        summary='; '.join(sid+': '+row['status'] for sid,row in sorted(failures.items()))
        reason='agreement producer failures '+identity[:16]+': '+summary[:1200]+'; details: agreement-producer-alert.json'
        write(path,dict(version=2,failures=failures,reason=reason))
    else:path.unlink(missing_ok=True)


def stable_reason(reason):
    reason=re.sub(r'/[^\s\'\"]*(?:agreement-replay|agreement-review|pilot-position|scope-measurement)-[^/\s\'\"]+',
                  '<model-work>',str(reason))
    return re.sub(r"/round-[0-9a-f]{32}(?=/|\s|$|['\"])", '/<retained-round>', reason)


def retain_diagnostic(state,sid,reason,write,*,error_type='ProducerFailure'):
    directory=Path(state)/'agreement-producer-errors';directory.mkdir(parents=True,exist_ok=True)
    path=directory/(hashlib.sha256(str(sid).encode()).hexdigest()+'.json')
    reason=str(reason)
    saved=None
    try:saved=json.loads(_bounded_read(path))
    except (OSError,ValueError,TypeError,RecursionError):saved=None
    if not isinstance(saved,dict) or saved.get('slice_id')!=sid or saved.get('reason')!=reason:
        write(path,_record_for_cap(sid,error_type,reason))
    try:raw=_bounded_read(path)
    except (OSError,ValueError):raise ValueError('retained diagnostic is not a bounded regular file') from None
    try:stored=json.loads(raw)['reason']
    except (KeyError,TypeError,ValueError,RecursionError):raise ValueError('retained diagnostic is not a bounded regular file') from None
    return dict(path=path.relative_to(Path(state)).as_posix(),sha256=hashlib.sha256(raw).hexdigest(),
                reason_sha256=hashlib.sha256(stable_reason(stored).encode()).hexdigest())


def verify_diagnostic_reference(state,sid,reference):
    """Carry a previously retained full diagnostic through bounded publication."""
    if not isinstance(reference,dict):raise ValueError('diagnostic reference is malformed')
    expected='agreement-producer-errors/'+hashlib.sha256(str(sid).encode()).hexdigest()+'.json'
    if reference.get('path')!=expected:raise ValueError('diagnostic reference path differs')
    path=Path(state)/expected
    try:raw=_bounded_read(path)
    except (OSError,ValueError):raise ValueError('diagnostic reference is not a bounded regular file') from None
    if hashlib.sha256(raw).hexdigest()!=reference.get('sha256'):
        raise ValueError('diagnostic reference digest differs')
    saved=json.loads(raw)
    reason=saved.get('reason') if isinstance(saved,dict) else None
    if not isinstance(saved,dict) or saved.get('slice_id')!=sid or not isinstance(reason,str):
        raise ValueError('diagnostic reference identity differs')
    reason_sha256=hashlib.sha256(stable_reason(reason).encode()).hexdigest()
    if reference.get('reason_sha256')!=reason_sha256:
        raise ValueError('diagnostic reference reason differs')
    return dict(path=expected,sha256=reference['sha256'],reason_sha256=reason_sha256)


def diagnostic(state, sid, error, write, prefix='AGREEMENT WARN'):
    message,reference=diagnostic_record(state,sid,error,write,prefix)
    return message


def diagnostic_record(state,sid,error,write,prefix='AGREEMENT WARN'):
    reference=retain_diagnostic(state,sid,str(error),write,error_type=type(error).__name__)
    path=Path(state)/reference['path']
    message=prefix+': '+stable_reason(str(error))[:500]+'; details: '+str(path)
    return message,reference


def report_failure(state, sid, error, write):
    message=diagnostic(state,sid,error,write)
    try:publish_results(state,[dict(slice_id=sid,status='failed',reason=str(error))],write)
    except (OSError,ValueError,KeyError,TypeError) as failure:
        # Diagnostic evidence survives a broken health record too. Never
        # replace corrupt prior failure bytes with an invented empty state.
        message+='; health publication unavailable: '+type(failure).__name__
    return message
