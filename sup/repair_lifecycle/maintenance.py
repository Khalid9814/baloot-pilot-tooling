"""Trusted-host operator maintenance using the existing host CLI boundary.

This is not model authority. Purpose narrows the protocol; it does not isolate
trusted host processes from one another. The operator supplies reviewed exact
proof bytes and a CAS inventory. No migration or credit runs automatically.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from .records import digest, read
from . import rounds


def proof(path, expected, pr, kind):
    raw = read(path, 256 * 1024)
    if raw is None or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('reviewed operator proof bytes differ')
    record = json.loads(raw)
    if (record.get('schema') != 'repair-maintenance/v1' or record.get('pr') != pr or
            record.get('repo') != 'Khalid9814/baloot-platform' or record.get('operation') != kind or
            not isinstance(record.get('reason'), str) or not record['reason'].strip() or
            not isinstance(record.get('sources'), dict) or not record['sources']):
        raise ValueError('explicit reviewed maintenance evidence required')
    # Sources are captured content receipts, not URLs to current mutable state.
    for name, value in record['sources'].items():
        if (not isinstance(name, str) or not name or not isinstance(value, str) or
                len(value) != 64 or any(c not in '0123456789abcdef' for c in value)):
            raise ValueError('invalid maintenance source receipt')
    return record, raw


def perform(state, pr, kind, proof_path, expected):
    if os.environ.get('BALOOT_HOST', 'khalidWorks') != 'khalidWorks':
        raise ValueError('repair maintenance requires the trusted central host CLI')
    if kind not in ('adopt', 'credit'): raise ValueError('unknown repair maintenance operation')
    state = Path(state); sup = Path(__file__).resolve().parents[1]
    record, raw = proof(proof_path, expected, pr, kind)
    purpose = 'adopt-accounting' if kind == 'adopt' else 'credit-rounds'
    env = dict(os.environ, BALOOT_STATE=str(state))
    claimed = subprocess.run(['bash', str(sup / 'claim.sh'), purpose, str(pr), 'khalidWorks', str(os.getpid())],
                             capture_output=True, text=True, timeout=40, env=env)
    if claimed.returncode: raise ValueError('maintenance claim unavailable; existing custody retained')
    generation = claimed.stdout.strip()
    lease = dict(host='khalidWorks', pid=os.getpid(), generation=generation)
    from .records import lease_identity
    from claim_snapshot import acquire, release, validate_locked
    identity = lease_identity(state, pr, lease)['identity']
    holder = dict(host='khalidWorks', pid=os.getpid(), boot_id=identity['boot'],
                  start_time=identity['created'], claim_generation=generation)
    snapshot = None
    try:
        snapshot = acquire(state, pr, holder)
        from pr_lifecycle import claim_mutex, load, save
        with claim_mutex(state):
            validate_locked(state, pr, holder, snapshot['token'])
            if (state / f'.owner-consume-{pr}.json').exists() or (state / f'.owner-consume-{pr}.json').is_symlink():
                raise ValueError('owner continuation consumption pending')
            row = load(state, pr)
            if read(state / f'claimlock-{pr}' / 'purpose', 128) != (purpose + '\n').encode():
                raise ValueError('maintenance purpose differs')
            if kind == 'adopt':
                if row.get('grant'):
                    from .api import ceiling
                    ceiling(state,pr,row)
                if record.get('unknown') is not False:
                    raise ValueError('unknown prior allowance cannot be adopted as a new budget')
                request = dict(inventory=record.get('inventory'), baseline=record.get('baseline'),
                               reason=record['reason'], token=expected[:32])
                row = rounds.adopt(state, pr, row, request, lease)
            else:
                from .api import ceiling
                ceiling(state, pr, row)  # Preserve current continuation and later denials.
                request = dict(attempts=record.get('attempts'), reason=record['reason'],
                               proof_sha256=expected, checkpoint=record.get('checkpoint'))
                row = rounds.credit(state, pr, row, request, lease)
                from .regate import require
                require(state,pr,row,digest(request))
            # Retain the exact reviewed evidence in the SAME atomic authoritative
            # transaction. Replayed credit cannot erase or rewrite primary evidence.
            records = row.setdefault('maintenance_proofs', {})
            if expected in records and records[expected] != raw.hex(): raise ValueError('maintenance proof collision')
            records[expected] = raw.hex()
            validate_locked(state, pr, holder, snapshot['token'])
            save(state / f'pr-lifecycle-{pr}.json', row, durable=True)
            validate_locked(state, pr, holder, snapshot['token'])
            save(state / f'fixcount-{pr}', str(rounds.count(row)) + '\n', text=True, durable=True)
            return dict(count=rounds.count(row), proof_sha256=expected,
                        reconciliation='fresh bound gate evidence required; existing incident/evidence preserved')
    finally:
        try:
            if snapshot is not None:
                release(state, pr, holder, snapshot['token'])
        finally:
            subprocess.run(['bash', str(sup / 'claim.sh'), 'release', str(pr), 'khalidWorks',
                            str(os.getpid()), generation], timeout=40, env=env, check=True)
