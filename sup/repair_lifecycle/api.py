"""Existing lifecycle RPC extension; no payload can waive lease or Owner checks."""
import errno
import json
import re
from pathlib import Path
from . import checkpoints, rounds
from .records import digest, lease_identity, read, repair_protocol

OPS = {'round-view', 'round-reserve', 'round-step', 'round-complete', 'round-regated', 'checkpoint'}


def read_limit(state):
    try:
        raw = read(Path(state) / 'fix-round-limit', 64, missing=b'5')
        if not (re.fullmatch(rb'[0-9]{1,64}', raw) or re.fullmatch(rb'[0-9]{1,63}\n', raw)):
            raise ValueError('invalid repair round limit')
        limit = int(raw)
        if not 1 <= limit <= 1000:
            raise ValueError('invalid repair round limit')
        return limit
    except ValueError as exc:
        raise ValueError('invalid repair round limit') from exc
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise ValueError('invalid repair round limit') from exc
        raise


def ceiling(state, pr, row):
    limit = read_limit(state)
    if row.get('grant'):
        from owner_continuation import verify_grant
        verified, limit = verify_grant(state, pr, rounds.current(state, pr, row), limit,
                                       row.get('incident_sha256', ''))
        if verified != row['grant']: raise ValueError('current continuation grant differs')
    return limit


def dispatch(state, pr, row, op, payload, lease, *, head_observation=None):
    lease_identity(state, pr, lease)
    if read(Path(state)/f'claimlock-{pr}'/'purpose',128,missing=b'repair\n')!=b'repair\n':
        raise ValueError('maintenance lease cannot run repair operations')
    repair_protocol(state, pr, lease)
    if not isinstance(payload, dict): raise ValueError('repair operation payload must be an object')
    from .regate import pending, completed
    result = {};reviewed_limit=None
    if op == 'checkpoint':
        if set(payload) != {'kind', 'inputs_sha256'}: raise ValueError('invalid checkpoint payload')
        identity=digest(checkpoints.source_identity(pr,row,payload['kind'],payload['inputs_sha256']))
        reuse=bool(row.get('grant') and row.get('grant_checkpoint')==identity and not row['stopped'])
        if reuse:ceiling(state,pr,row)  # Same checkpoint still needs current chained authority.
        result['checkpoint'] = checkpoints.stop(state, pr, row, payload['kind'], payload['inputs_sha256'],reuse=reuse)
        result['outcome']='same-authorized-checkpoint' if reuse else 'stopped'
    elif op == 'round-regated':
        ceiling(state,pr,row)
        row=completed(state,pr,row,payload,head_observation)
    elif op == 'round-complete':
        row = rounds.complete(state, pr, row, payload, lease)
    else:
        rounds.ledger(row)
        if op == 'round-view':
            if payload: raise ValueError('round view takes no payload')
            reviewed_limit=ceiling(state,pr,row)
        elif pending(row):
            raise ValueError('credited environment round requires fresh bound gate evidence before another writer')
        elif op == 'round-step':
            if row['stopped']: raise ValueError('repair checkpoint blocks another writer substep')
            checkpoints.check_current(state, pr, row)
            reviewed_limit=ceiling(state, pr, row)  # Recheck later denial before every effect.
            row, result['launch'] = rounds.step(state, pr, row, payload, lease)
        elif op == 'round-reserve':
            checkpoints.check_current(state, pr, row)
            limit=ceiling(state,pr,row);reviewed_limit=limit
            if rounds.count(row)>=limit and rounds.active(row,lease_identity(state,pr,lease)) is None:
                result['checkpoint']=checkpoints.stop(state,pr,row,'round-limit',digest(dict(limit=limit,pr=pr)))
                result['blocked']='repair allowance exhausted'
            else:
                row, result['attempt'] = rounds.reserve(state, pr, row, payload, lease, limit)
        else: raise ValueError('unknown repair operation')
    result['regate_required']=bool(pending(row))
    result['guidance_pending']=rounds.guidance_pending(state,pr,row) if 'rounds' in row else False
    if 'rounds' in row:
        result['count'] = rounds.count(row)
        if op in ('round-view', 'round-reserve', 'round-step') and not result.get('blocked'):
            result['ceiling'] = reviewed_limit
    return row, result


def request(signature):
    if not isinstance(signature, str) or len(signature) > 32768:
        raise ValueError('invalid bounded repair RPC payload')
    return json.loads(bytes.fromhex(signature).decode())
