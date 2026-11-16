"""Code-owned proof that an exact PR holder implements the Task GO fence.

All entry points require the caller's existing central claim mutex. Legacy
repair protocol negotiation never establishes this independent capability.
"""
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

from repair_lifecycle.records import digest, lease_identity, read
from . import records

ENDPOINT = 'claim-task-repair-v2'
PROTOCOL = 'task-publication-v1'
MARKER = 'task-protocol.json'


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _identity(value):
    _require(isinstance(value, dict) and type(value.get('pid')) is int and value['pid'] > 0 and
             isinstance(value.get('boot'), str) and bool(value['boot']) and
             type(value.get('created')) in (int, float) and math.isfinite(value['created']) and value['created'] > 0,
             'task-holder-identity-unavailable')
    return {key: value[key] for key in ('pid', 'boot', 'created')}


def _task_identity(row):
    ref=row.get('source_profile_ref')
    _require(isinstance(ref,dict) and set(ref)=={'schema','digest'} and
             ref['schema']=='task-source-profile-reference/v1' and
             isinstance(ref['digest'],str) and re.fullmatch('[0-9a-f]{64}',ref['digest']),
             'task-capability-complete-source-reference-required')
    return dict(task_code=row['task_code'], generation=row['generation'], packet_sha256=records.packet(row),
                source_profile_ref=dict(ref))


def _find(state, pr):
    """Exact bound custody or retained actual creation receipt; never PR titles."""
    _require(type(pr) is int and pr > 0, 'task-capability-invalid-pr')
    hits = []
    for path in sorted(records.member(state, 'task-leases').glob('*.json')):
        row = records.load(path, 4 * 1024 * 1024)
        _require(isinstance(row, dict), 'task-capability-task-record-unreadable')
        found = row.get('pr') == pr
        if row.get('pr') is None:
            code = records.sid(row.get('task_code'))
            generation = row.get('generation')
            _require(isinstance(generation, str) and len(generation) == 32 and
                     all(c in '0123456789abcdef' for c in generation), 'task-capability-generation-invalid')
            intent = records.load(records.member(state, 'pr-creations/' + code + '-' + generation + '.json'))
            if intent is not None:
                _require(isinstance(intent, dict), 'task-capability-creation-unreadable')
                command = intent.get('command_receipt', {})
                if isinstance(command, dict) and command.get('number') == pr:
                    from repair_lifecycle.creation_records import request
                    from repair_lifecycle.creation_transport import created
                    req = request(intent.get('request'))
                    _require(created(intent) == pr and req['task_code'] == code and
                             req['task_generation'] == generation and req['packet_sha256'] == records.packet(row) and
                             req['branch'] == row.get('branch'), 'task-capability-creation-identity-conflict')
                    found = True
        if found:
            current = records.task(state, row.get('task_code'))
            _require(current == row, 'task-capability-task-changed')
            hits.append(row)
    _require(len(hits) <= 1, 'task-capability-task-pr-ambiguous')
    return hits[0] if hits else None


def admit_locked(state, pr, endpoint):
    """Called before claim creation; a caller cannot claim support via a flag."""
    state = records.root(state)
    _require(endpoint in ('claim', 'claim-repair-v1', ENDPOINT), 'task-capability-unknown-endpoint')
    task = _find(state, pr)
    if task is None:
        return None  # Existing legacy PR repair negotiation remains unchanged.
    _require(endpoint == ENDPOINT, 'task-capability-upgrade-required')
    task = records.current(state, task['task_code'], task['generation'])
    _require(task.get('effect_protocol') == PROTOCOL, 'task-capability-legacy-task-reconciliation-required')
    from .source_profiles import require
    require(state,task)
    return _task_identity(task)


def issue_locked(state, pr, lease):
    """Publish only after actual claim generation, holder and identity persist."""
    state = records.root(state)
    bound = lease_identity(state, pr, lease)
    identity = admit_locked(state, pr, ENDPOINT)
    if identity is None:
        return None
    task=records.current(state,identity['task_code'],identity['generation'])
    if bound['host']=='sknana':
        # Claim acquisition runs through the authenticated SSH command on the
        # central host. The worker proves its actual source profile at GO;
        # central /proc cannot observe a worker PID or source tree.
        from .publishers import authenticated_worker_peer
        authenticated_worker_peer()
    else:
        from .publishers import enclosing_creation_claim
        proof=enclosing_creation_claim(state,task,pr)
        if proof is None or proof.get('claim')!=bound:
            from .source_profiles import require_actor
            require_actor(state,task,bound)
    marker = dict(schema='task-claim-capability/v1', protocol=PROTOCOL, task=identity, claim=bound)
    path = records.member(state, f'claimlock-{pr}/' + MARKER)
    previous = records.load(path, 65536)
    _require(previous is None or previous == marker, 'task-capability-existing-marker-conflict')
    if previous is None:
        records.save(path, marker)
    return marker


def _claim(state, pr):
    directory = records.member(state, f'claimlock-{pr}')
    if not directory.exists():
        return None
    _require(directory.is_dir(), 'task-claim-custody-unsafe')
    holder = read(records.member(state, f'claimlock-{pr}/holder'), 512)
    generation = read(records.member(state, f'claimlock-{pr}/generation'), 128)
    _require(holder is not None and generation is not None, 'task-claim-custody-unavailable')
    parts = holder.decode().split()
    _require(len(parts) == 2 and parts[0] in ('khalidWorks', 'sknana') and parts[1].isdigit() and int(parts[1]) > 0,
             'task-claim-holder-unavailable')
    lease = dict(host=parts[0], pid=int(parts[1]), generation=generation.decode().strip())
    bound = lease_identity(state, pr, lease)
    return bound


def _legacy_stopped(state, task, host, saved):
    """An old coordinator's death alone never proves its publishers stopped.

    Only the exact original local holder has a retained Task-run association.
    A different repair owner, absent lifetime lock, remote census, or incomplete
    reference census remains reconciliation-required. This never removes a run.
    """
    from claim_identity import dead
    if (host != 'khalidWorks' or task.get('host') != host or
            _identity(saved) != _identity(task.get('identity')) or not dead(state, host, saved)):
        return None
    run_value = task.get('run')
    if not isinstance(run_value, str) or not run_value:
        return None
    run = Path(run_value)
    root = Path(state).parent / 'baloot-runs'
    if (not run.is_absolute() or run.parent != root or root.is_symlink() or run.is_symlink() or not run.is_dir() or run.stat().st_uid != os.getuid()):
        return None
    from resource_lifetime import owned
    if not owned(run):
        return None
    # No create/follow: a missing retained exclusion handle cannot prove lifetime.
    lock_root = root / '.resource-lifetimes'
    if lock_root.is_symlink():
        return None
    lock_path = lock_root / (hashlib.sha256(str(run.absolute()).encode()).hexdigest() + '.lock')
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        _require(stat.S_ISREG(os.fstat(fd).st_mode), 'task-legacy-run-lifetime-unsafe')
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        from reap import procs, under, used_paths
        refs = used_paths(procs())
        if any(under(value, str(run)) for value in refs):
            return None
        return dict(kind='legacy-holder-positive-death-and-run-exclusion', host=host,
                    identity=_identity(saved), run=str(run), lifetime_sha256=hashlib.sha256(str(lock_path).encode()).hexdigest())
    except (OSError, ValueError, PermissionError):
        return None
    finally:
        os.close(fd)


def _working_matches(raw, identity, host):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        return False
    if type(value) is int:
        return value == identity['pid']
    if not isinstance(value, dict) or value.get('host', host) != host:
        return False
    try:
        return _identity(value) == _identity(identity)
    except ValueError:
        return False


def inspect(state, taskrow, pr):
    """Read-only typed holder inventory; caller holds the central claim mutex."""
    state = records.root(state)
    _require(isinstance(taskrow, dict), 'task-capability-task-request-invalid')
    task = records.task(state, taskrow.get('task_code'))
    _require(task.get('effect_protocol') == PROTOCOL, 'task-capability-legacy-task-reconciliation-required')
    from .source_profiles import load
    load(state,task)  # A reference/digest alone is not the retained full stamp.
    _require(_task_identity(task) == _task_identity(taskrow) and task.get('pr') in (None, pr),
             'task-capability-current-task-conflict')
    exact = _find(state, pr)
    _require(exact is not None and _task_identity(exact) == _task_identity(task), 'task-capability-pr-origin-unavailable')
    inventory = {}; receipts = []
    claim = _claim(state, pr)
    claim_capable = False
    if claim is not None:
        marker = records.load(records.member(state, f'claimlock-{pr}/' + MARKER), 65536)
        expected = dict(schema='task-claim-capability/v1', protocol=PROTOCOL, task=_task_identity(task), claim=claim)
        inventory['claim'] = digest(claim)
        inventory['task_protocol'] = digest(marker)
        _require(marker is None or marker == expected, 'task-claim-capability-conflict')
        claim_capable = marker == expected
        if claim_capable:
            receipts.append(dict(kind='exact-task-go-capable-claim', claim=claim, marker_sha256=digest(marker)))
        else:
            proof = _legacy_stopped(state, task, claim['host'], claim['identity'])
            _require(proof is not None, 'task-legacy-claim-live-or-unknown: Task GO capability or positive holder/run proof required')
            receipts.append(proof)
    raw = read(records.member(state, f'working-{pr}'), 65536)
    if raw is not None:
        sha = hashlib.sha256(raw).hexdigest()
        inventory['working'] = sha
        owner = claim['identity'] if claim_capable else _identity(task.get('identity'))
        host = claim['host'] if claim_capable else task.get('host')
        projection = dict(path=f'working-{pr}', sha256=sha)
        retained = projection in task.get('projections', [])
        if _working_matches(raw, owner, host) and (claim_capable or retained):
            receipts.append(dict(kind='exact-task-go-capable-working', path=f'working-{pr}', sha256=sha,
                                 host=host, identity=_identity(owner)))
        else:
            # Do not infer host or owner from an untyped standalone PID file.
            proof = _legacy_stopped(state, task, task.get('host'), task.get('identity')) if retained and _working_matches(raw, task['identity'], task.get('host')) else None
            _require(proof is not None, 'task-legacy-working-live-or-unknown: exact retained capability required')
            receipts.append(proof)
    return dict(schema='task-claim-inspection/v1', task=_task_identity(task), pr=pr,
                inventory=inventory, registry_sha256=digest(inventory), receipts=receipts)


def enforce_no_legacy(state, taskrow, pr):
    return inspect(state, taskrow, pr)


def guard_reclaim_locked(state, pr):
    """Do not launder an unregistered legacy publisher through stale replacement."""
    state = records.root(state)
    task = _find(state, pr)
    if task is None:
        return
    enforce_no_legacy(state, task, pr)
    # This is a local census, not terminal preparation and not a network call.
    # drain calls inspect, never guard_reclaim_locked, so there is no recursion.
    from .publishers import drain
    drain(state, task, pr)


def release_locked(state,pr):
    """Exact voluntary release cannot erase terminal or unretired effect custody."""
    task=_find(state,pr)
    if task is None:return
    records.current(state,task['task_code'],task['generation'])
    if read(records.member(state,f'working-{pr}'),65536) is not None:
        raise ValueError('Task working projection requires exact owned cleanup before release')
    from . import publishers
    if publishers.enclosing_creation_claim(state,task,pr) is None:
        publishers.drain(state,task,pr)
