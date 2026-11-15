"""One central charged repair attempt per claim, with immutable writer substeps.

A reservation is charged before launch. Missing completion is unknown, never a
free retry. Metadata/admission/review and transport recovery do not reserve.
Legacy adoption is explicit, even for an absent or zero compatibility counter.
"""
import hashlib
import json
import re
from pathlib import Path
from .records import digest, lease_identity, legacy_count, legacy_inventory, read

SCHEMA = 'repair-rounds/v1'


def ledger(row):
    value = row.get('rounds')
    if value is None: raise ValueError('repair accounting adoption required')
    if (not isinstance(value, dict) or value.get('schema') != SCHEMA or
            type(value.get('baseline')) is not int or value['baseline'] < 0 or
            not isinstance(value.get('attempts'), list) or not isinstance(value.get('credits'), list)):
        raise ValueError('invalid central repair accounting')
    seen = set()
    for ordinal, attempt in enumerate(value['attempts'], 1):
        if (attempt.get('ordinal') != ordinal or attempt.get('id') in seen or
                attempt.get('id') != digest(attempt.get('reservation')) or
                not isinstance(attempt.get('steps'), list)):
            raise ValueError('invalid immutable repair attempt')
        seen.add(attempt['id'])
    credited = set(); credit_ids = set()
    for receipt in value['credits']:
        if (receipt.get('id') != digest(receipt.get('request')) or receipt['id'] in credit_ids or
                not isinstance(receipt['request'].get('attempts'), list)):
            raise ValueError('invalid repair credit receipt')
        for identity in receipt['request']['attempts']:
            if identity not in seen or identity in credited: raise ValueError('unbound or duplicate repair credit')
            credited.add(identity)
        credit_ids.add(receipt['id'])
    return value


def count(row):
    value = ledger(row)
    return value['baseline'] + len(value['attempts']) - sum(len(r['request']['attempts']) for r in value['credits'])


def current(state, pr, row=None):
    if row is None:
        from pr_lifecycle import load
        row = load(state, pr)
    # Read-only compatibility for pre-migration Owner custody. A reserve never
    # uses this fallback and requires explicit adopted accounting instead.
    return count(row) if 'rounds' in row else legacy_count(state, pr)


def adopt(state, pr, row, request, lease):
    identity = lease_identity(state, pr, lease)
    if set(request) != {'inventory', 'baseline', 'reason', 'token'}:
        raise ValueError('explicit repair adoption fields required')
    if (type(request['baseline']) is not int or request['baseline'] < 0 or
            not isinstance(request['reason'], str) or not request['reason'].strip() or
            not re.fullmatch('[0-9a-f]{32}', request['token'])):
        raise ValueError('invalid repair baseline adoption')
    receipt = dict(request=request, lease=identity)
    if 'rounds' in row:
        if ledger(row)['adoption']['request'] != request: raise ValueError('repair baseline already adopted')
        return row
    if request['inventory'] != legacy_inventory(state, pr): raise ValueError('legacy repair state changed before adoption')
    # Explicit supervisor adoption may account for a proven stale/reset legacy
    # counter, but may never erase even the observed compatibility charge.
    if request['baseline'] < legacy_count(state, pr): raise ValueError('adoption cannot discard observed repair charges')
    anchor=dict(incident=row.get('incident_sha256',''),checkpoint=request['baseline'],spent=0)
    if row.get('grant'):
        grant=json.loads(read(Path(state)/f'owner-continue-{pr}',16384) or b'null')
        if (not isinstance(grant,dict) or type(grant.get('checkpoint')) is not int or
                grant['checkpoint']>request['baseline'] or grant.get('incident_sha256','')!=anchor['incident']):
            raise ValueError('legacy continuation requires exact adoption anchor')
        anchor.update(checkpoint=grant['checkpoint'],spent=request['baseline']-grant['checkpoint'])
    receipt['legacy_anchor']=anchor
    row['rounds'] = dict(schema=SCHEMA, baseline=request['baseline'], adoption=receipt, attempts=[], credits=[])
    return row


def active(row, identity):
    value = ledger(row)
    return next((item for item in value['attempts'] if item['reservation']['lease'] == identity), None)


def reserve(state, pr, row, request, lease, ceiling):
    identity = lease_identity(state, pr, lease)
    value = ledger(row)
    if set(request) != {'head', 'inputs_sha256', 'guidance_sha256'} or not re.fullmatch('[0-9a-f]{40}', request['head']) or not re.fullmatch('[0-9a-f]{64}', request['inputs_sha256']):
        raise ValueError('exact repair head and input digest required')
    if request['guidance_sha256'] != (guidance_digest(state,pr) or '-'):
        raise ValueError('delivered supervisor guidance differs from current central content')
    old = active(row, identity)
    reservation = dict(pr=int(pr), lease=identity, inputs=request,guidance_sha256=request['guidance_sha256'])
    if old is not None:
        if old['reservation'] != reservation: raise ValueError('repair reservation identity differs')
        if old.get('completion') is not None: raise ValueError('completed repair attempt cannot start again')
        return row, old['id']
    if row['stopped']: raise ValueError('repair checkpoint requires owner disposition')
    if count(row) >= ceiling: raise ValueError('repair allowance exhausted')
    if len(value['attempts']) >= 10000: raise ValueError('repair attempt history requires archival, never reset')
    reservation_id = digest(reservation)
    value['attempts'].append(dict(id=reservation_id, ordinal=len(value['attempts']) + 1,
                                  reservation=reservation, steps=[], completion=None))
    return row, reservation_id


def attempt_for(state, pr, row, request, lease):
    identity = lease_identity(state, pr, lease)
    value = ledger(row)
    result = next((a for a in value['attempts'] if a['id'] == request.get('attempt')), None)
    if result is None or result['reservation']['lease'] != identity:
        raise ValueError('repair attempt belongs to another process lease')
    return result


def step(state, pr, row, request, lease):
    attempt = attempt_for(state, pr, row, request, lease)
    if (set(request) != {'attempt', 'head', 'prompt_sha256', 'flow', 'ordinal', 'guidance_sha256'} or
            not re.fullmatch('[0-9a-f]{40}', request['head']) or
            not re.fullmatch('[0-9a-f]{64}', request['prompt_sha256']) or
            request['flow'] not in ('prep-implementation', 'prep-fix', 'prep-conflict', 'prep-selfcheck', 'prep-gate', 'prep-hook') or
            type(request['ordinal']) is not int or request['ordinal'] < 1):
        raise ValueError('invalid repair writer substep')
    if (request['guidance_sha256'] != attempt['reservation']['guidance_sha256'] or
            request['guidance_sha256'] != (guidance_digest(state,pr) or '-')):
        raise ValueError('delivered supervisor guidance changed after repair reservation')
    if attempt['completion'] is not None: raise ValueError('repair attempt is complete')
    position = request['ordinal'] - 1
    if position < len(attempt['steps']):
        if attempt['steps'][position] != request: raise ValueError('repair substep identity differs')
        return row, False  # Observation, never another launch permission.
    if position != len(attempt['steps']): raise ValueError('repair substep sequence has a gap')
    if len(attempt['steps']) >= 32: raise ValueError('repair writer substep bound exhausted')
    attempt['steps'].append(request)
    return row, True


def complete(state, pr, row, request, lease):
    attempt = attempt_for(state, pr, row, request, lease)
    if (set(request) != {'attempt', 'status', 'head'} or
            request['status'] not in ('completed', 'interrupted') or
            not re.fullmatch('[0-9a-f]{40}', request['head'])):
        raise ValueError('invalid repair completion')
    if attempt['completion'] not in (None, request): raise ValueError('repair completion already recorded differently')
    attempt['completion'] = request
    return row


def credit(state, pr, row, request, lease):
    identity = lease_identity(state, pr, lease)
    value = ledger(row)
    if (set(request) != {'attempts', 'reason', 'proof_sha256', 'checkpoint'} or
            not isinstance(request['attempts'], list) or not request['attempts'] or
            request['attempts'] != sorted(set(request['attempts'])) or
            not isinstance(request['reason'], str) or not request['reason'].strip() or
            not re.fullmatch('[0-9a-f]{64}', request['proof_sha256'])):
        raise ValueError('exact attempts and supervisor environment-fix proof required')
    credit_id = digest(request)
    if any(r['id'] == credit_id for r in value['credits']): return row
    if request['checkpoint'] != row.get('incident_sha256', ''): raise ValueError('repair incident changed before credit')
    if row['stopped']: raise ValueError('credit cannot release a stopped repair checkpoint')
    known = {a['id']: a for a in value['attempts']}
    credited = {a for r in value['credits'] for a in r['request']['attempts']}
    for attempt_id in request['attempts']:
        attempt = known.get(attempt_id)
        if attempt is None or attempt_id in credited: raise ValueError('unknown or already credited attempt')
        # Unknown attempts are charged until resolved through exact custody;
        # an operator reason alone is not proof that an unknown effect stopped.
        if attempt['completion'] is None or attempt['completion']['status'] != 'completed':
            raise ValueError('unresolved repair attempt cannot be credited')
        if attempt['reservation']['lease'] == identity: raise ValueError('a worker cannot credit its own repair attempt')
    value['credits'].append(dict(id=credit_id, request=request, lease=identity))
    return row


def guidance_digest(state,pr):
    raw=read(Path(state)/f'guidance-{pr}.md',1024*1024)
    return hashlib.sha256(raw).hexdigest() if raw else None


def guidance_pending(state,pr,row):
    current=guidance_digest(state,pr)
    if current is None:return False
    attempts=ledger(row)['attempts']
    return not attempts or not attempts[-1]['steps'] or attempts[-1]['reservation'].get('guidance_sha256')!=current
