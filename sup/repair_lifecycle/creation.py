"""Fresh creation owns POST provenance; missing responses never authorize zero."""
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic as _monotonic
from contextlib import contextmanager
from . import creation_records as records
from . import creation_transport as transport
from .creation_ready import fresh, ready, receipt
from .records import digest, read as read_record
from .rounds import count
from .creation_recovery import current

__all__ = ('create', 'ready')


@contextmanager
def locked(state):
    from pr_lifecycle import claim_mutex
    with claim_mutex(state):
        yield


def same(path, row):
    current = records.load(path)
    if current != row: raise ValueError('creation intent changed; existing custody retained')
    return current


def answer(row):
    return dict(number=row['command_receipt']['number'], url=row['command_receipt']['url'],
                creation_receipt=row['creation_receipt'])


def ensure_empty_decision_inventory(state):
    """Publish the initial empty generation before the first leased claim."""
    from decision_inventory import PATTERN, publish_current
    from pr_lifecycle import claim_mutex
    inventory = Path(state) / 'decision-inventory.json'
    if read_record(inventory, 1024 * 1024) is not None:
        return
    with claim_mutex(state):
        if read_record(inventory, 1024 * 1024) is not None:
            return
        if any(PATTERN.fullmatch(path.name) for path in Path(state).iterdir()):
            raise ValueError('decision inventory unavailable')
        publish_current(state, locked=True)


def recover(state, path, row):
    """Recover only our committed lifecycle; never reset later attempts."""
    from .records import read
    pr = transport.verify(row)
    raw = read(Path(state) / f'pr-lifecycle-{pr}.json')
    if raw is None: return None
    import json
    value = json.loads(raw)
    if not fresh(state, pr, value): raise ValueError('existing repair lifecycle requires reviewed adoption')
    adoption = value['rounds']['adoption']
    if adoption['creation_receipt'] != row['creation_receipt']:
        raise ValueError('another creation receipt owns this lifecycle')
    from pr_lifecycle import save
    save(Path(state) / f'fixcount-{pr}', str(count(value)) + '\n', text=True, durable=True)
    row = dict(row, phase='completed'); records.save(path, row)
    return answer(row)


def acquired(state, req, pr):
    sup = Path(__file__).resolve().parents[1]
    ensure_empty_decision_inventory(state)
    argv = ['bash', str(sup / 'claim.sh'), 'claim-repair-leased-v1', str(pr), req['host'], str(req['pid'])]
    if req['host'] == 'sknana':
        argv += [req['boot'], str(req['created'])]
    result = subprocess.run(argv, env=dict(os.environ, BALOOT_STATE=str(state)),
                            capture_output=True, text=True, timeout=40)
    try:
        claimed = json.loads(result.stdout)
    except (ValueError, TypeError):
        claimed = None
    holder = claimed.get('holder') if isinstance(claimed, dict) else None
    generation = holder.get('claim_generation') if isinstance(holder, dict) else None
    token = claimed.get('token') if isinstance(claimed, dict) else None
    lease_path = Path(state) / f'.claim-lease-{pr}.json'
    try:
        lease_raw = read_record(lease_path, 4 * 1024 * 1024)
        lease_row = json.loads(lease_raw) if lease_raw is not None else None
    except (OSError, ValueError, TypeError):
        lease_row = None
    revision = lease_row.get('revision') if isinstance(lease_row, dict) else None
    if (result.returncode or
            not isinstance(holder, dict) or set(holder) != {
                'host', 'pid', 'boot_id', 'start_time', 'claim_generation'
            } or holder.get('host') != req['host'] or type(holder.get('pid')) is not int or
            not isinstance(holder.get('boot_id'), str) or not holder['boot_id'] or
            type(holder.get('start_time')) not in (int, float) or
            not isinstance(generation, str) or re.fullmatch('[0-9a-f]{32}', generation) is None or
            type(revision) is not int or revision < 1 or
            not isinstance(token, str) or re.fullmatch('[0-9a-f]{32}', token) is None or
            lease_row.get('holder') != holder):
        raise ValueError('actual fresh PR claim unavailable; creation receipt retained')
    base = dict(host=holder['host'], pid=holder['pid'], generation=generation)
    from .records import lease_identity
    identity = lease_identity(state, pr, base)['identity']
    holder = dict(host=base['host'], pid=base['pid'], boot_id=identity['boot'],
                  start_time=identity['created'], claim_generation=generation)
    return dict(claim=base, holder=holder, revision=revision, token=token)


def released(state, pr, claim):
    sup = Path(__file__).resolve().parents[1]
    from claim_snapshot import release
    base = claim['claim']
    try:
        release(state, pr, claim['holder'], claim['token'])
    finally:
        try:
            result = subprocess.run(['bash', str(sup / 'claim.sh'), 'release', str(pr), base['host'],
                                     str(base['pid']), base['generation']],
                                    env=dict(os.environ, BALOOT_STATE=str(state)),
                                    capture_output=True, text=True, timeout=40)
        except Exception as exc:
            raise ValueError('fresh PR claim release unresolved; retain custody') from exc
        if result.returncode:
            raise ValueError('fresh PR claim release unresolved; retain custody')


def create(state, value, *, existing_pr=None):
    """Trusted central host wrapper; no network while the claim mutex is held."""
    if os.environ.get('BALOOT2_SHADOW','1')!='0':
        raise ValueError('fresh creation disabled in preview; explicit live-write opt-in required')
    if os.environ.get('BALOOT_HOST', 'khalidWorks') != 'khalidWorks':
        raise ValueError('fresh creation requires the trusted central host CLI')
    if existing_pr is not None and (type(existing_pr) is not int or existing_pr<=0):
        raise ValueError('exact existing PR number required for creation recovery')
    req = records.request(value); state = Path(state)
    with locked(state):
        path = records.path(state, req, create=existing_pr is None); row = records.load(path)
        if row is None:
            if existing_pr is not None:
                raise ValueError('existing PR requires retained successful creation receipt or reviewed adoption')
            identity = records.lease(state, req)
            row = dict(schema='repair-creation/v1', request=req, request_sha256=digest(req),
                       lease=identity, phase='sending')
            records.save(path, row); send = True
        else:
            pr = transport.created(row) if row['phase']!='sending' else None
            if existing_pr is not None and pr != existing_pr:
                raise ValueError('existing PR has no matching retained successful creation receipt')
            current(state,row,req,pr)
            if row['phase'] == 'sending':
                raise ValueError('creation outcome unproved; explicit reviewed adoption required')
            if row['phase'] in ('verified', 'completed'):
                if row.get('creation_receipt') != receipt(row): raise ValueError('creation receipt changed')
                result = recover(state, path, row)
                if result is not None: return result
                if row['phase'] == 'completed':
                    raise ValueError('completed creation lost its lifecycle; reviewed adoption required')
            send = False
    if send:
        command = transport.create(state, req)
        with locked(state):
            same(path, row)
            row = dict(row, command_receipt=command, phase='created'); records.save(path, row)
    if row['phase'] == 'created':
        # Retry only this read after a known successful create; never POST again.
        observation = transport.observe(req, transport.created(row),state)
        with locked(state):
            same(path, row)
            row = dict(row, provider_receipt=observation, phase='verified')
            row['creation_receipt'] = receipt(row); records.save(path, row)
    pr = transport.verify(row)
    with locked(state):
        same(path, row)
        current(state,row,req,pr)
        result = recover(state, path, row)
        if result is not None: return result
        records.history(state, pr)
    claim = acquired(state, req, pr)
    try:
        # The claim fences local writers. Re-observe remote identity after
        # acquiring it, outside the mutex, before granting a fresh zero.
        final_observation=transport.observe(req,pr,state)
        final_observed_at=_monotonic() # Local code-owned clock, never provider/caller JSON.
        def require_fresh_observation():
            if not 0<=_monotonic()-final_observed_at<=2:
                raise ValueError('final PR identity observation expired; creation receipt retained')
        with locked(state):
            require_fresh_observation()
            same(path, row)
            current(state,row,req,pr)
            from claim_snapshot import validate_locked
            validate_locked(state, pr, claim['holder'], claim['token'])
            row=dict(row,provider_receipt=final_observation)
            row['creation_receipt']=receipt(row)
            require_fresh_observation()
            records.save(path,row)
            require_fresh_observation()
            validate_locked(state, pr, claim['holder'], claim['token'])
            records.initialize(state, pr, row, claim['claim'])
            from pr_lifecycle import save
            require_fresh_observation()
            validate_locked(state, pr, claim['holder'], claim['token'])
            save(state / f'fixcount-{pr}', '0\n', text=True, durable=True)
            require_fresh_observation()
            validate_locked(state, pr, claim['holder'], claim['token'])
            row = dict(row, phase='completed')
            records.save(path, row)
        return answer(row)
    finally:
        released(state, pr, claim)
