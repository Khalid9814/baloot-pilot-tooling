"""Bounded wire, session and record helpers for the Task GO facade."""
import base64, hashlib, ipaddress, json, math, os, re
from pathlib import Path
from . import records


def encode(value):
    if isinstance(value, bytes): return value
    if isinstance(value, str): return value.encode('utf-8')
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode('utf-8')


def peer(environ=None):
    env=os.environ if environ is None else environ
    fields=env.get('SSH_CONNECTION','').split()
    if len(fields)!=4 or ('SSH_CLIENT' in env and env['SSH_CLIENT'].split()!=[fields[0],fields[1],fields[3]]):
        raise ValueError('Task GO authenticated peer unavailable')
    try:
        ports=[str(int(fields[i])) for i in (1,3)]
        if any(not 0<int(x)<=65535 for x in ports): raise ValueError
        return [str(ipaddress.ip_address(fields[0])),ports[0],str(ipaddress.ip_address(fields[2])),ports[1]]
    except ValueError: raise ValueError('Task GO authenticated peer unavailable')


def issuer(path='/home/khalid/.ssh/id_ed25519.pub',expected_uid=1000):
    try:
        info=Path(path).lstat()
        if info.st_uid!=expected_uid or info.st_mode&0o022: raise ValueError
        fields=(records.read(path,4096) or b'').decode('ascii').strip().split()
        key=base64.b64decode(fields[1],validate=True)
        if not fields[0].startswith('ssh-') or not key: raise ValueError
        return hashlib.sha256(key).hexdigest()
    except (OSError,ValueError,IndexError): raise ValueError('Task GO authenticated peer unavailable')


def session(provider):
    value=provider() if provider is not None else {'peer':peer(),'issuer_key_sha256':issuer(),'account':'khalid'}
    if (not isinstance(value,dict) or set(value)!={'peer','issuer_key_sha256','account'} or value.get('account')!='khalid' or
        not isinstance(value.get('peer'),list) or len(value['peer'])!=4 or not all(isinstance(x,str) for x in value['peer']) or
        not re.fullmatch('[0-9a-f]{64}',str(value.get('issuer_key_sha256','')))):
        raise ValueError('Task GO authenticated peer unavailable')
    try:
        client,cp,server,sp=value['peer']; ports=[str(int(cp)),str(int(sp))]
        if any(not 0<int(x)<=65535 for x in ports): raise ValueError
        normalized=[str(ipaddress.ip_address(client)),ports[0],str(ipaddress.ip_address(server)),ports[1]]
    except ValueError: raise ValueError('Task GO authenticated peer unavailable')
    return dict(value,peer=normalized)


def actor(value):
    return (isinstance(value,dict) and set(value)=={'pid','boot','created'} and type(value.get('pid')) is int and
            value['pid']>0 and isinstance(value.get('boot'),str) and bool(value['boot']) and
            type(value.get('created')) in (int,float) and math.isfinite(value['created']))


def worker_claim(value):
    if (not isinstance(value,dict) or type(value.get('pr')) is not int or not isinstance(value.get('generation'),str) or
        not re.fullmatch('[0-9a-f]{32}',value['generation'])): raise ValueError('invalid worker claim')
    return {'pr':value['pr'],'generation':value['generation']}


def profile(task_row,provider):
    if provider is None:
        from . import source_profile
        return source_profile.capture()
    return provider(None,task_row)


def task(state,code,generation):
    from .go import _fail
    row=records.task(state,code)
    if row['generation']!=generation: _fail('Task GO Task generation differs from current Task')
    try: return records.current(state,code,generation)
    except ValueError as error:
        if 'terminal task intent' in str(error) or 'cannot publish' in str(error): _fail('Task GO terminal barrier active')
        raise


def profile_identity(state,row,provider):
    from . import source_profiles
    from .go import _fail
    value=source_profiles.require(state,row) if provider is None else provider(state,row); ref=row.get('source_profile_ref')
    if (not isinstance(value,dict) or value.get('schema')!='task-source-profile/v2' or not isinstance(ref,dict) or
        ref.get('schema')!='task-source-profile-reference/v1' or not re.fullmatch('[0-9a-f]{64}',str(value.get('digest',''))) or
        value.get('digest')!=ref.get('digest')): _fail('Task GO profile differs from Task reference')
    return value


def effect(kind,mode,paths):
    from .go import _fail
    if not isinstance(kind,str) or kind not in {'publish','create','admission','bind-locks','writer','projection'}:
        _fail('Task GO effect kind is unknown')
    if not isinstance(paths,list) or any(not isinstance(path,str) for path in paths): _fail('Task GO projection differs')
    if kind!='projection':
        if mode is not None or paths: _fail('Task GO message shape differs')
    elif (mode not in ('capture','working') or not 1<=len(paths)<=64 or len(set(paths))!=len(paths) or
          any(not path or path.startswith('/') or '..' in Path(path).parts or str(Path(path))!=path for path in paths)):
        _fail('Task GO projection differs')


def paths(state,generation,publication):
    return (records.member(state,f'task-publications/{generation}/{publication}.json'),
            records.member(state,f'.task-close/task-effect-go/{publication}.json'),
            records.member(state,f'.task-close/worker-completions/{publication}.json'))


def expire(state,now):
    from .go import _fail
    base=records.member(state,'task-publications')
    if not base.exists(): return
    for directory in base.iterdir():
        if directory.is_symlink(): _fail('Task GO generation directory is unsafe')
        for found in directory.glob('*.json'):
            file=records.member(state,found.relative_to(state))
            try: row=records.load(file)
            except (ValueError,UnicodeError,RecursionError): _fail('Task GO reservation is corrupt')
            reservation(row);phase=row['phase']
            deadline=row.get('deadline') if phase=='starting' else row.get('custody_deadline')
            if phase in ('starting','registered') and isinstance(deadline,(int,float)) and now>=deadline: records.save(file,dict(row,phase='expired',expired_at=now))


def claim(state,pr,value):
    from .go import _fail
    if value is None:
        if pr is not None: _fail('Task GO claim is missing')
        return None
    if not isinstance(value,dict) or type(pr) is not int or value.get('pr')!=pr: _fail('Task GO claim differs from canonical claim')
    path=records.member(state,f'claimlock-{pr}/generation')
    try: generation=(records.read(path,128) or b'').decode('ascii').strip()
    except (OSError,ValueError): _fail('Task GO claim is missing')
    if not re.fullmatch('[0-9a-f]{32}',generation): _fail('Task GO claim is missing')
    if value.get('generation')!=generation: _fail('Task GO claim generation differs')
    return {'pr':pr,'generation':generation}


_RESERVATION_FIELDS=set('schema publication_id task_code generation packet_sha256 effect_kind pr claim host source_profile_sha256 holder actor peer issuer_key_sha256 account request_token_sha256 token token_sha256 phase created_at deadline custody_deadline mode paths'.split())
def reservation(row):
    from .go import _fail
    if (not isinstance(row,dict) or not _RESERVATION_FIELDS<=row.keys() or row.get('schema')!='task-publication/v1' or row.get('phase') not in ('starting','registered','completed','expired')): _fail('Task GO reservation is corrupt')
    return row

def challenge(row):
    return dict(schema='worker-task-challenge/v1',publication_id=row['publication_id'],token=row['token'],
        source_profile_sha256=row['source_profile_sha256'],holder=row['holder'],mode=row['mode'],paths=row['paths'],
        generation=row['generation'],packet_sha256=row['packet_sha256'],
        claim_generation=row['claim']['generation'] if row['claim'] else None,
        pr=row['pr'],kind=row['effect_kind'],worker_peer=row['peer'])


def binding_differs(reservation, row, profile, claim):
    """Compare every independently mutable canonical Task binding."""
    return any((reservation.get('task_code') != row.get('task_code'),
        reservation.get('generation') != row.get('generation'),
        reservation.get('packet_sha256') != records.packet(row),
        reservation.get('pr') != row.get('pr'),
        reservation.get('holder') != records.context(row),
        reservation.get('host') != row.get('host'),
        reservation.get('source_profile_sha256') != profile.get('digest'),
        reservation.get('claim') != claim))


def receipt(message, reservation):
    return dict(schema='task-effect-go-receipt/v1', publication_id=reservation['publication_id'],
        task_code=reservation['task_code'], generation=reservation['generation'],
        packet_sha256=reservation['packet_sha256'], pr=reservation['pr'],
        source_profile_sha256=reservation['source_profile_sha256'], peer=reservation['peer'],
        issuer_key_sha256=reservation['issuer_key_sha256'], account=reservation['account'],
        actor=message['actor'], challenge=message['challenge'])
