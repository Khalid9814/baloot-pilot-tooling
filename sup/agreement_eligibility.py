"""Chooser requests which may enter packet agreement production."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
from pathlib import Path


def eligible(request, row, state):
    if row.get('kind') != 'PR' or row.get('status') not in ('TODO', 'QUEUED'):
        return False
    if request.get('request') == 'AGREEMENT':
        return True
    if request.get('request') == 'AMEND':
        return row.get('packet_state') == 'EXISTING_NEEDS_AMEND'
    return (request.get('request') == 'WRITE' and row.get('packet_state') == 'TO_WRITE'
            and not row.get('packet_source') and
            not os.path.lexists(Path(state)/'plan-packets'/(row['slice_id']+'.md')))
