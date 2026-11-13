#!/usr/bin/env python3
"""Bind an admitted slice's locks after the pilot opens its PR."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import time
from pathlib import Path
from plan_locks import Locks
p=argparse.ArgumentParser();p.add_argument('slice_id');p.add_argument('pr',type=int)
p.add_argument('--locks',default='/home/khalid/work/codex-tasks/locks')
a=p.parse_args()
if Path(a.locks).exists():
    Locks(a.locks,time.time(),[],lambda n:None,lambda s:True).bind(a.slice_id,a.pr)
