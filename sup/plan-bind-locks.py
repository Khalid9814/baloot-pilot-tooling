#!/usr/bin/env python3
"""Bind an admitted slice's locks after the pilot opens its PR."""
import argparse
import time
from pathlib import Path
from plan_locks import Locks
p=argparse.ArgumentParser();p.add_argument('slice_id');p.add_argument('pr',type=int)
p.add_argument('--locks',default='/home/khalid/work/codex-tasks/locks')
a=p.parse_args()
if Path(a.locks).exists():
    Locks(a.locks,time.time(),[],lambda n:None,lambda s:True).bind(a.slice_id,a.pr)
