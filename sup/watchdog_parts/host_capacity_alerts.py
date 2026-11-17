"""Watchdog observation of host capacity freshness (issue #17, slice 2).

The exchange is optional until its state directory is present. Once enabled,
stale or unreadable capacity observations are reported without aborting detector 11.
"""
from pathlib import Path
import time

from host_capacity import freshness


def alerts(state):
    try:
        directory = Path(state) / 'host-capacity'
        if not directory.exists() and not directory.is_symlink():
            return {}
        return freshness.alerts(state, now_ns=time.time_ns())
    except Exception:  # Any unreadable state is reported; it never aborts detector 11.
        return {'host-capacity-observation': ('WARN', 'host capacity state unreadable')}
