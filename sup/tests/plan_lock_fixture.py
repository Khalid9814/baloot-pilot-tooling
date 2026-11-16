"""Private active Task custody for real lock API qualification fixtures.

This helper creates no terminal event, publisher-drain receipt or Completion
result. Terminal-positive integration belongs to the actual close-engine tests.
"""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import uuid


def binding_context(locks, sid, pr, *, state=None, packet=None):
    """Reserve actual process custody; retain this acquisition's exact UUIDs."""
    from task_custody import reserve
    from pr_lifecycle import save
    state = Path(state) if state is not None else locks.root / '.fixture-task-state' / uuid.uuid4().hex
    state.mkdir(parents=True, exist_ok=True)
    packet = packet if packet is not None else 'TASK_CODE: ' + sid + '\n'
    captured = [copy.deepcopy(row) for _, row in locks.records() if row['slice_id'] == sid]
    if not captured:
        raise ValueError('fixture must acquire actual locks before recording task custody')
    # reserve obtains real boot/start identity for this test process; no fake
    # creator death/time is used to gain terminal-release authority.
    lease = reserve(state, packet, 'khalidWorks', os.getpid())
    path = state / 'task-leases' / (sid + '.json')
    with (state / '.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if json.loads(path.read_bytes()) != lease:
            raise ValueError('fixture canonical reservation changed')
        # Direct private fixture setup models the trusted supervisor handoff;
        # callers still execute actual Locks.bind central reads and exact CAS.
        lease.update(phase='bound', pr=pr, lock_rows=captured)
        save(path, lease)
    return dict(state=str(state), task_generation=lease['generation'],
                packet_sha256=hashlib.sha256(packet.encode()).hexdigest(), expected_rows=captured)


def bind(locks, sid, pr, *, state=None, packet=None):
    context = binding_context(locks, sid, pr, state=state, packet=packet)
    return locks.bind(sid, pr, **context)
