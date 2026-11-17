"""Watchdog observation of host capacity freshness (issue #17, slice 2).

The exchange is optional until its state directory is present. Each host
stores only its peer's observation (ap3_sync_capacity in cmdlink-worker.sh),
so only the peer of BALOOT_HOST is checked. Stale or unreadable observations,
or an unknown local host identity, are reported without aborting detector 11.
"""
import os
from pathlib import Path
import time

from host_capacity import freshness

PEER = {'khalidWorks': 'sknana', 'sknana': 'khalidWorks'}


def alerts(state):
    try:
        directory = Path(state) / 'host-capacity'
        if not directory.exists() and not directory.is_symlink():
            return {}
        peer = PEER.get(os.environ.get('BALOOT_HOST', ''))
        if peer is None:
            return {'host-capacity-observation': ('WARN', 'host capacity: local host identity unknown')}
        return freshness.alerts(state, now_ns=time.time_ns(), hosts=(peer,))
    except Exception:  # Any unreadable state is reported; it never aborts detector 11.
        return {'host-capacity-observation': ('WARN', 'host capacity state unreadable')}
