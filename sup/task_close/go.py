"""Unwired, fail-closed Task effect GO protocol.

Only ``issue`` creates authority. Worker supplied values are evidence and are
checked against the retained reservation and authenticated session.
"""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import time

from . import records, source_profiles

_now = time.time
_KINDS = {'publish', 'create', 'admission', 'bind-locks', 'writer', 'projection'}
_CHALLENGE = {'schema','publication_id','token','source_profile_sha256','holder','mode','paths',
              'task_code','generation','packet_sha256','pr','kind','worker_peer'}
_HEX64 = re.compile(r'[0-9a-f]{64}')


def _fail(message):
    raise ValueError(message)


def _json(value, limit=65536):
    try:
        raw = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
        if len(raw) > limit: _fail('Task GO message shape differs')
        return raw
    except (TypeError, RecursionError): _fail('Task GO message shape differs')


def _peer(environ=None):
    env = os.environ if environ is None else environ
    fields = env.get('SSH_CONNECTION', '').split()
    client = env.get('SSH_CLIENT')
    if len(fields) != 4 or (client is not None and client.split()[:3] != fields[:3]):
        _fail('Task GO authenticated peer unavailable')
    try:
        return [str(ipaddress.ip_address(fields[0])), str(int(fields[1])),
                str(ipaddress.ip_address(fields[2])), str(int(fields[3]))]
    except ValueError: _fail('Task GO authenticated peer unavailable')


def _issuer(path='/home/khalid/.ssh/id_ed25519.pub'):
    try:
        p = Path(path); st = p.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 1000 or st.st_mode & 0o022:
            raise ValueError
        fields = p.read_text(encoding='ascii').strip().split()
        if len(fields) < 2: raise ValueError
        key = __import__('base64').b64decode(fields[1], validate=True)
        if not key: raise ValueError
        return hashlib.sha256(key).hexdigest()
    except (OSError, ValueError, IndexError): _fail('Task GO authenticated peer unavailable')


def _task(state, code, generation):
    row=records.task(state,code)
    if row['generation'] != generation: _fail('Task GO Task generation differs from current Task')
    try: row = records.current(state, code, generation)
    except ValueError as error:
        if 'terminal task intent' in str(error) or 'cannot publish' in str(error):
            _fail('Task GO terminal barrier active')
        raise
    return row


def _profile(state, row, provider):
    value = (source_profiles.require(state, row) if provider is None else provider(state, row))
    ref = row.get('source_profile_ref')
    if (not isinstance(value, dict) or value.get('schema') != 'task-source-profile/v2' or
            not isinstance(ref, dict) or ref.get('schema') != 'task-source-profile-reference/v1' or
            value.get('digest') != ref.get('digest')):
        _fail('Task GO profile differs from Task reference')
    return value


def _effect(kind, mode, paths):
    if kind not in _KINDS: _fail('Task GO effect kind is unknown')
    if kind != 'projection':
        if mode is not None or paths != []: _fail('Task GO message shape differs')
    elif (mode not in ('capture','working') or not isinstance(paths,list) or not 1 <= len(paths) <= 64 or
          len(set(paths)) != len(paths) or any(not isinstance(p,str) or not p or p.startswith('/') or
          '..' in Path(p).parts or str(Path(p)) != p for p in paths)):
        _fail('Task GO projection differs')


def _paths(state, generation, publication):
    return (records.member(state, f'task-publications/{generation}/{publication}.json'),
            records.member(state, f'.task-close/task-effect-go/{publication}.json'),
            records.member(state, f'.task-close/worker-completions/{publication}.json'))


def _expire(state, now):
    base=records.member(state,'task-publications');
    if not base.exists(): return
    for file in base.glob('*/*.json'):
        row=records.load(file)
        if not isinstance(row,dict) or row.get('phase') not in ('starting','registered'): continue
        deadline=row.get('deadline') if row.get('phase')=='starting' else row.get('custody_deadline')
        if isinstance(deadline,(int,float)) and now >= deadline:
            row=dict(row,phase='expired',expired_at=now); records.save(file,row)


def begin(state, *, task_code, generation, kind, request_token, session_provider=None,
          profile_provider=None, publication_id=None, mode=None, paths=None, claim=None):
    paths=[] if paths is None else paths; _effect(kind,mode,paths)
    if not isinstance(request_token,str) or not _HEX64.fullmatch(request_token): _fail('Task GO message shape differs')
    pub=publication_id or os.urandom(16).hex()
    if not re.fullmatch('[0-9a-f]{32}',pub): _fail('Task GO message shape differs')
    session=(session_provider() if session_provider else dict(peer=_peer(),issuer_key_sha256=_issuer(),account='khalid'))
    if set(session)!={'peer','issuer_key_sha256','account'} or session['account']!='khalid':
        _fail('Task GO authenticated peer unavailable')
    with records.locked(state):
        _expire(state,_now()); row=_task(state,task_code,generation); profile=_profile(state,row,profile_provider)
        digest=records.packet(row); holder=records.context(row)
        target,_,_=_paths(state,generation,pub); token_hash=hashlib.sha256(request_token.encode()).hexdigest()
        parent=target.parent
        if parent.exists():
            for other in parent.glob('*.json'):
                prior=records.load(other)
                if prior.get('request_token_sha256')==token_hash and prior.get('peer')==session['peer']:
                    same=(prior.get('task_code')==task_code and prior.get('generation')==generation and
                          prior.get('packet_sha256')==digest and prior.get('effect_kind')==kind and
                          prior.get('source_profile_sha256')==profile['digest'] and prior.get('mode')==mode and
                          prior.get('paths')==paths and prior.get('pr')==row.get('pr') and prior.get('claim')==claim)
                    if not same: _fail('Task GO begin replay conflicts with reservation')
                    return prior,_challenge(prior)
        if target.exists():
            old=records.load(target)
            if old.get('request_token_sha256')!=token_hash or old.get('peer')!=session['peer'] or old.get('effect_kind')!=kind:
                _fail('Task GO begin replay conflicts with reservation')
            return old, _challenge(old)
        if parent.exists():
            for other in parent.glob('*.json'):
                prior=records.load(other)
                if prior.get('phase') in ('starting','registered') and prior.get('effect_kind')==kind:
                    _fail('Task GO effect already has unresolved custody')
        token=os.urandom(32).hex(); now=_now()
        reservation=dict(schema='task-publication/v1',publication_id=pub,task_code=task_code,generation=generation,
            packet_sha256=digest,effect_kind=kind,pr=row.get('pr'),claim=claim,host=row.get('host'),
            source_profile_sha256=profile['digest'],holder=holder,actor=holder['identity'],peer=session['peer'],
            issuer_key_sha256=session['issuer_key_sha256'],account='khalid',request_token_sha256=token_hash,
            token=token,token_sha256=hashlib.sha256(token.encode()).hexdigest(),phase='starting',created_at=now,
            deadline=now+600,custody_deadline=now+86400,mode=mode,paths=paths)
        records.save(target,reservation); return reservation,_challenge(reservation)


def _challenge(row):
    return dict(schema='worker-task-challenge/v1',publication_id=row['publication_id'],token=row['token'],
        source_profile_sha256=row['source_profile_sha256'],holder=row['holder'],mode=row['mode'],paths=row['paths'],
        task_code=row['task_code'],generation=row['generation'],packet_sha256=row['packet_sha256'],pr=row['pr'],
        kind=row['effect_kind'],worker_peer=row['peer'])


def accept(challenge, *, task_row, claim=None, profile_provider=None, actor=None, actual_profile_digest=None):
    if not isinstance(challenge,dict) or set(challenge)!=_CHALLENGE: _fail('Task GO message shape differs')
    if challenge.get('schema')!='worker-task-challenge/v1': _fail('Task GO challenge schema differs')
    if task_row.get('generation')!=challenge['generation']: _fail('Task GO Task generation differs from current Task')
    if claim is not None and claim.get('generation')!=task_row['generation']: _fail('Task GO claim generation differs')
    if claim is None and task_row.get('claim_required'): _fail('Task GO claim is missing')
    ref=task_row.get('source_profile_ref',{}).get('digest')
    digest=actual_profile_digest
    if digest is None:
        if profile_provider is None:
            from . import source_profile
            profile=source_profile.capture()
        else: profile=profile_provider(None,task_row)
        digest=profile.get('digest') if isinstance(profile,dict) else None
    if digest!=ref or digest!=challenge['source_profile_sha256']:
        _fail('Task GO profile differs from Task reference')
    if actor is None or not all(k in actor for k in ('pid','boot','created')):
        _fail('Task GO actor identity differs')
    return dict(schema='task-effect-go/v1',publication_id=challenge['publication_id'],challenge=challenge,
                actor={k:actor[k] for k in ('pid','boot','created')})


def issue(state, message, *, session_provider, profile_provider=None):
    if not isinstance(message,dict) or set(message)!={'schema','publication_id','challenge','actor'}:
        _fail('Task GO message shape differs')
    if message['schema']!='task-effect-go/v1': _fail('Task GO message shape differs')
    challenge=message['challenge']
    if not isinstance(challenge,dict) or set(challenge)!=_CHALLENGE: _fail('Task GO message shape differs')
    with records.locked(state):
        _expire(state,_now()); pub=message['publication_id']; generation=challenge['generation']
        reservation_path,receipt_path,_=_paths(state,generation,pub)
        reservation=records.load(reservation_path)
        if not isinstance(reservation,dict): _fail('Task GO reservation is missing')
        row=_task(state,reservation['task_code'],generation); _profile(state,row,profile_provider)
        session=session_provider()
        if (session.get('peer')!=reservation['peer'] or session.get('issuer_key_sha256')!=reservation['issuer_key_sha256'] or
            session.get('account')!='khalid' or challenge.get('token')!=reservation.get('token')):
            _fail('Task GO session differs from reservation')
        if message['actor']!=reservation['actor']: _fail('Task GO actor identity differs')
        if challenge!=_challenge(reservation): _fail('Task GO message shape differs')
        existing=records.load(receipt_path)
        receipt=dict(schema='task-effect-go/v1',scope='authenticated-worker-session/v1',publication_id=pub,
            run_custody_id=reservation.get('run_custody_id',pub),task_code=row['task_code'],generation=generation,
            packet_sha256=records.packet(row),pr=reservation['pr'],effect_kind=reservation['effect_kind'],
            source_profile_sha256=reservation['source_profile_sha256'],publisher=reservation['holder'],
            actor=message['actor'],holder=reservation['holder'],mode=reservation['mode'],paths=reservation['paths'],
            token_sha256=reservation['token_sha256'],worker_peer=reservation['peer'],
            issuer_key_sha256=reservation['issuer_key_sha256'])
        if existing is not None:
            if existing!=receipt: _fail('Task GO replay conflicts with durable receipt')
            return existing
        if reservation.get('phase')!='starting': _fail('Task GO reservation phase is unknown')
        receipt_path.parent.mkdir(parents=True,exist_ok=True); records.save(receipt_path,receipt)
        records.save(reservation_path,dict(reservation,phase='registered',run_custody_id=pub,publisher=reservation['holder']))
        return receipt


def finish(state, publication_id, *, task_code, generation, completion, profile_provider=None):
    with records.locked(state):
        _expire(state,_now()); row=_task(state,task_code,generation); _profile(state,row,profile_provider)
        reservation_path,receipt_path,complete_path=_paths(state,generation,publication_id)
        reservation=records.load(reservation_path); receipt=records.load(receipt_path)
        if not isinstance(reservation,dict) or not isinstance(receipt,dict): _fail('Task GO reservation or receipt is missing')
        if reservation.get('phase')!='registered': _fail('Task GO reservation phase is unknown')
        if not isinstance(completion,dict) or set(completion)!={'publication_id','actor','status'} or completion['publication_id']!=publication_id or completion['actor']!=receipt['actor'] or completion['status'] not in ('completed','failed'):
            _fail('Task GO completion identity differs')
        saved=dict(schema='worker-completion/v1',**completion)
        if complete_path.exists():
            if records.load(complete_path)!=saved: _fail('Task GO completion replay differs')
        else: records.save(complete_path,saved)
        records.save(reservation_path,dict(reservation,phase='completed',completed_at=_now()))
        return records.load(complete_path)
