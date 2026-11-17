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
import re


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


def observe(state,pr,*,current,cap,incident='',repo='Khalid9814/baloot-platform',ledger=None,chain=None):
    """Return the current grant's authority and remaining round ceiling.

    The record alone is only a projection. An existing grant is valid only
    when the canonical owner chain, incident, live count, and configured cap
    all pass verify_grant. Missing grants use the ordinary configured ceiling;
    malformed, stale, or superseded grants are observable as invalid.
    """
    if type(current) is not int or current<0 or type(cap) is not int or cap<1:
        raise ValueError('continuation observation needs an exact current count and cap')
    try:grant=load(state,pr,repo)
    except FileNotFoundError:
        return dict(exists=False,valid=False,checkpoint=0,allowance=cap,spent=current,
                    ceiling=cap,reason='no active continuation grant')
    except (OSError,ValueError,TypeError,KeyError) as error:
        return dict(exists=True,valid=False,checkpoint=None,allowance=None,spent=None,ceiling=None,
                    reason=type(error).__name__+': '+str(error)[:240])
    checkpoint_value=grant.get('checkpoint') if isinstance(grant,dict) else None
    allowance=grant.get('allowance') if isinstance(grant,dict) else None
    try:
        from owner_continuation import verify_grant
        identity,ceiling=verify_grant(state,pr,current,cap,incident,repo,ledger=ledger,chain=chain)
        if (not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{64}',identity) or
                type(ceiling) is not int or ceiling<current):
            raise ValueError('verified continuation ceiling is malformed')
        spent=allowance-(ceiling-current)
        if spent<0 or spent>allowance:raise ValueError('verified continuation allowance accounting differs')
        return dict(exists=True,valid=True,checkpoint=checkpoint_value,allowance=allowance,
                    spent=spent,ceiling=ceiling,identity=identity,reason='')
    except (OSError,ValueError,TypeError,KeyError) as error:
        return dict(exists=True,valid=False,checkpoint=checkpoint_value,allowance=allowance,
                    spent=None,ceiling=None,reason=type(error).__name__+': '+str(error)[:240])
