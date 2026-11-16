"""Read-only accounting authority from actual creation or reviewed maintenance."""
import hashlib
import json
from pathlib import Path
import re
from . import creation_records as records
from .records import digest, read
from .rounds import ledger
from .creation_transport import verify


def receipt(row):
    return digest(dict(schema='repair-creation-proof/v1', request_sha256=row['request_sha256'],
                       lease=row['lease'], command=row['command_receipt'], provider=row['provider_receipt']))


def fresh(state, pr, value):
    rounds = ledger(value); adoption = rounds.get('adoption', {})
    source = adoption.get('creation_source', {})
    if set(source) != {'task_code', 'task_generation'}: return False
    sid = source['task_code']; generation = source['task_generation']
    if (not isinstance(sid, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,127}', sid) or
            not isinstance(generation, str) or not re.fullmatch('[0-9a-f]{32}', generation)): return False
    path = records.directory(state, 'pr-creations') / (sid + '-' + generation + '.json')
    row = records.load(path)
    if not isinstance(row, dict): return False
    req = records.request(row.get('request')); records.validate(row, req)
    if req['task_code']!=sid or req['task_generation']!=generation:return False
    if (row['phase'] not in ('verified', 'completed') or verify(row) != pr or
            row.get('creation_receipt') != receipt(row) or adoption.get('creation_receipt') != receipt(row) or
            rounds['baseline'] != 0 or adoption.get('legacy_anchor') != dict(incident='', checkpoint=0, spent=0)):
        return False
    return True


def maintenance(pr, value):
    rounds = ledger(value); adoption = rounds.get('adoption', {})
    request = adoption.get('request', {})
    for sha, encoded in value.get('maintenance_proofs', {}).items():
        if not re.fullmatch('[0-9a-f]{64}', str(sha)) or not isinstance(encoded, str): continue
        raw = bytes.fromhex(encoded)
        if hashlib.sha256(raw).hexdigest() != sha: continue
        proof = json.loads(raw)
        if (proof.get('schema') == 'repair-maintenance/v1' and proof.get('operation') == 'adopt' and
                proof.get('repo') == records.REPO and type(proof.get('pr')) is int and proof['pr'] == pr and
                proof.get('unknown') is False and type(proof.get('baseline')) is int and
                proof['baseline'] == rounds['baseline'] and request == dict(inventory=proof.get('inventory'),
                    baseline=proof['baseline'], reason=proof.get('reason'), token=sha[:32]) and
                isinstance(proof.get('reason'), str) and proof['reason'].strip() and
                isinstance(proof.get('sources'), dict) and proof['sources'] and
                all(isinstance(k, str) and k and isinstance(v, str) and re.fullmatch('[0-9a-f]{64}', v)
                    for k, v in proof['sources'].items())):
            return True
    return False


def ready(state, pr):
    """No writes, remote reads, migration, implicit adoption or scalar fallback."""
    if type(pr) is not int or pr <= 0: return False
    try:
        value = json.loads(read(Path(state) / f'pr-lifecycle-{pr}.json') or b'null')
        if not isinstance(value, dict): return False
        if ledger(value)['adoption'].get('creation_receipt'):
            return fresh(state, pr, value)
        return maintenance(pr, value)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
