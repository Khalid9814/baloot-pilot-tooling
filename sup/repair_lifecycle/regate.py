"""Credit requests fresh gate evidence without rewriting existing primary custody."""
import hashlib
import json
import time
from pathlib import Path
from .records import read


def evidence(state, pr):
    path = Path(state) / f'evidence-{pr}.md'
    raw = read(path)
    side = read(Path(str(path) + '.identity.json'), 16384)
    return dict(sha256=None if raw is None else hashlib.sha256(raw).hexdigest(),
                identity=None if side is None else hashlib.sha256(side).hexdigest(),
                run=json.loads(side).get('run') if side is not None else None)


def pending(row):
    done = {item['credit'] for item in row.get('credit_regated', [])}
    return [receipt for receipt in row.get('credit_regate', []) if receipt['credit'] not in done]


def require(state, pr, row, credit_id):
    receipts = row.setdefault('credit_regate', [])
    if not any(item['credit'] == credit_id for item in receipts):
        receipts.append(dict(credit=credit_id, before=evidence(state, pr)))


class HeadObservation:
    """Internal transport result, never reconstructed from an RPC payload."""
    def __init__(self, pr, head):
        self.pr, self.head, self.observed = pr, head, time.monotonic()


def observe(pr):
    from primary_evidence import current_head
    return HeadObservation(pr, current_head(pr))


def completed(state, pr, row, request, observation):
    if set(request) != {'head', 'run', 'sha256'}: raise ValueError('bound fresh gate receipt required')
    from primary_evidence import verify
    path = Path(state) / f'evidence-{pr}.md'
    if type(observation) is not HeadObservation or observation.pr != pr:
        raise ValueError('code-owned pre-lock current head observation required')
    if not 0 <= time.monotonic() - observation.observed <= 2.0:
        raise ValueError('current head observation expired while waiting for claim mutex; retry re-gate')
    if observation.head != request['head']: raise ValueError('PR moved during environment re-gate')
    verify(path, pr, request['head'])
    observed = evidence(state, pr)
    if (observed['sha256'] != request['sha256'] or observed['run'] != request['run']):
        raise ValueError('fresh primary evidence differs from re-gate receipt')
    receipts = pending(row)
    if any(item['before']['run'] == request['run'] for item in receipts):
        raise ValueError('credit requires a new gate producer run')
    if receipts and 'rounds' in row:
        from .rounds import ledger
        credits = {item['id']: item['request'] for item in ledger(row)['credits']}
        for receipt in receipts:
            credit = credits.get(receipt['credit'])
            if credit is None:
                raise ValueError('credit re-gate receipt has no matching repair credit')
            if credit['checkpoint'] != row.get('incident_sha256', ''):
                raise ValueError('repair incident changed before re-gate')
    for receipt in receipts:
        row.setdefault('credit_regated', []).append(dict(credit=receipt['credit'], result=request))
    return row
