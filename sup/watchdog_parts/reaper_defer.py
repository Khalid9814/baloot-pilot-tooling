"""Watchdog observation of repeated global reaper defers (issue #22).

reap.py counts consecutive global cleanup defers in baloot-state/reaper-defer.json.
Three in a row is a WARN, six a CRIT; unreadable state is reported, never hidden.
"""
import json
from pathlib import Path


def alerts(state):
    path = Path(state) / 'reaper-defer.json'
    try:
        if path.is_symlink():
            raise ValueError('symlink reaper defer state')
        if not path.is_file():
            return {}
        row = json.loads(path.read_text())
        count = int(row.get('consecutive', 0))
        if count < 3:
            return {}
        reason = str(row.get('last_reason', ''))[:120]
        return {'reaper-defer': ('CRIT' if count >= 6 else 'WARN',
                                 f'disk cleanup deferred {count} times in a row: {reason}')}
    except Exception:  # Any unreadable state is reported; it never aborts detector 11.
        return {'reaper-defer-observation': ('WARN', 'reaper defer state unreadable or malformed')}
