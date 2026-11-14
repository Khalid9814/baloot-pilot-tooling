"""Supervisor-owned admission identity retained when an exact PR is opened."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from contextlib import contextmanager

HEX40 = re.compile(r'[0-9a-f]{40}')
HEX64 = re.compile(r'[0-9a-f]{64}')
SID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
URL = re.compile(r'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-[0-9]+')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(row):
    return (json.dumps(row, sort_keys=True)+'\n').encode()


def receipt_path(state, sid):
    if not isinstance(sid, str) or not SID.fullmatch(sid) or sid in ('.', '..', 'NO_TASK'):
        raise ValueError('invalid admission slice')
    return Path(state)/'plan-admission-receipts'/(sid+'.json')


def admission(admitted, raw):
    sid = admitted['slice_id']; receipt_path('.', sid)
    agreement = admitted.get('agreement')
    bases = re.findall(rb'^MEASURED_BASE: ([0-9a-f]{40})$', raw, re.M)
    if agreement is not None:
        if len(bases) != 1 or not isinstance(agreement, dict):
            raise ValueError('agreement admission needs one measured base')
        if (any(not HEX64.fullmatch(str(agreement.get(k, ''))) for k in
                ('packet_sha256', 'agreement_sha256', 'inputs_sha256')) or
                agreement['packet_sha256'] != digest(raw) or
                not URL.fullmatch(str(agreement.get('agreement_url', '')))):
            raise ValueError('incomplete exact-byte agreement admission')
    return dict(kind='plan-admission-v1', slice_id=sid, packet_sha256=digest(raw),
                packet_hash=admitted['packet_hash'], measured_base=bases[0].decode() if len(bases)==1 else None,
                agreement=agreement)


def atomic(path, raw):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink(): raise ValueError('symlink admission record')
    fd, tmp = tempfile.mkstemp(prefix='.plan-binding-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(raw); out.flush(); os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)


START = '<!-- pilot-plan-admission:v1 -->'
END = '<!-- /pilot-plan-admission:v1 -->'


def provenance(admitted):
    return START+'\n```json\n'+json.dumps(admitted, sort_keys=True)+'\n```\n'+END


def verify_body(body, admitted):
    if not isinstance(body, str) or body.count(START)!=1 or body.count(END)!=1:
        raise ValueError('missing or ambiguous pilot admission provenance')
    start=body.index(START); end=body.index(END)+len(END)
    if body[start:end] != provenance(admitted):
        raise ValueError('PR body admission provenance differs')


@contextmanager
def authority(state):
    # Same mutex as chooser publication: readers cannot observe a receipt whose
    # durable admission-history append is still pending or being rolled back.
    with (Path(state).parent/'.baloot.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise ValueError('admission publication busy; retry')
        yield


def trusted_admission(state,sid,packet):
    with authority(state):
        return _trusted_admission(state,sid,packet)


def _trusted_admission(state, sid, packet):
    source=receipt_path(state,sid)
    if source.is_symlink(): raise ValueError('symlink admission record')
    admitted=json.loads(source.read_bytes())
    expected=admission(dict(slice_id=sid,packet_hash=admitted['packet_hash'],
                            agreement=admitted['agreement']),Path(packet).read_bytes())
    if admitted!=expected: raise ValueError('opened PR packet differs from admitted packet')
    return admitted


def prepare_body(state, sid, packet, body_path):
    admitted=trusted_admission(state,sid,packet)
    path=Path(body_path); raw=path.read_bytes(); body=raw.decode('utf-8')
    if START in body or END in body:
        verify_body(body,admitted)
    else:
        # Preserve every authored byte; append only the pilot-owned record.
        atomic(path,raw+b'\n\n'+provenance(admitted).encode()+b'\n')
    return admitted


def remote_identity(pr, row, head, branch, base):
    if type(pr) is not int or pr<=0 or not HEX40.fullmatch(head):
        raise ValueError('invalid PR identity')
    if (row.get('number')!=pr or row.get('state')!='OPEN' or
            row.get('headRefOid')!=head or row.get('headRefName')!=branch or
            row.get('baseRefName')!=base):
        raise ValueError('PR branch/head/base/open-state differs')


def recovery_body(state, sid, packet, pr, row, head, branch, base, output):
    """Prepare only a missing pilot block from the freshly fetched remote prose."""
    remote_identity(pr,row,head,branch,base)
    admitted=trusted_admission(state,sid,packet)
    body=row.get('body')
    if not isinstance(body,str):raise ValueError('remote PR body is unreadable')
    if START in body or END in body:
        verify_body(body,admitted)
        return 'current'
    atomic(output,body.encode()+b'\n\n'+provenance(admitted).encode()+b'\n')
    return 'repair'


def bind(state, sid, packet, pr, row, head, branch, base):
    """Only reconciled remote identity may bind trusted pre-implementation bytes."""
    remote_identity(pr,row,head,branch,base)
    state = Path(state)
    with authority(state):
        # Revalidate trusted state and the remotely observed PR body together.
        admitted = _trusted_admission(state, sid, packet)
        verify_body(row.get('body'), admitted)
        record = dict(kind='plan-pr-agreement-v1', pr=pr, head=head,
                      head_ref=branch, base_ref=base, admission=admitted)
        target = state/'plan-pr-agreements'/f'{pr}.json'
        if target.is_symlink(): raise ValueError('symlink PR binding')
        if target.exists():
            previous=json.loads(target.read_bytes())
            if (not HEX40.fullmatch(str(previous.get('head',''))) or
                    any(previous.get(k)!=v for k,v in record.items() if k!='head')):
                raise ValueError('PR already has another admission binding')
            # Recovery may publish a further author repair on the same PR.
            # Keep the first binding immutable and retain each freshly checked
            # head separately; neither event may replace its admitted authority.
        else:
            atomic(target, encode(record))
        observed=state/'plan-pr-agreement-observations'/str(pr)/(head+'.json')
        if observed.is_symlink():raise ValueError('symlink PR observation')
        if observed.exists():
            if json.loads(observed.read_bytes())!=record:raise ValueError('different PR observation')
        else:atomic(observed,encode(record))
        return record

