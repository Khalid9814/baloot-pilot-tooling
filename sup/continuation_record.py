"""Shared structural reader for owner continuation records (not authorization)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
from pathlib import Path


def unique(pairs):
    row={}
    for key,value in pairs:
        if key in row:raise ValueError('duplicate continuation field')
        row[key]=value
    return row


def load(state,pr,repo='Khalid9814/baloot-platform'):
    path=Path(state)/f'owner-continue-{pr}'
    if path.is_symlink():raise ValueError('symlink continuation')
    row=json.loads(path.read_bytes(),object_pairs_hook=unique)
    if (not isinstance(row,dict) or row.get('operation')!='continue' or row.get('repo')!=repo or
        type(row.get('pr')) is not int or row['pr']!=int(pr) or
        type(row.get('checkpoint')) is not int or row['checkpoint']<0 or
        type(row.get('allowance')) is not int or row['allowance']<1):
        raise ValueError('invalid continuation identity/checkpoint/allowance')
    return row


def checkpoint(state,pr):
    try:return load(state,pr)['checkpoint']
    except FileNotFoundError:return 0  # Absence is the initial checkpoint; corruption is observable.
