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
import json
import os
import time
from plan_locks import Locks
from repair_lifecycle.records import read

p = argparse.ArgumentParser()
p.add_argument('slice_id')
p.add_argument('pr', type=int)
p.add_argument('--locks', default='/home/khalid/work/codex-tasks/locks')
p.add_argument('--state', default=os.environ.get('BALOOT_STATE'))
p.add_argument('--task-generation', required=True)
p.add_argument('--packet-sha256', required=True)
p.add_argument('--expected-locks', required=True, help='captured exact lock rows JSON file')
a = p.parse_args()
if not a.state:
    p.error('--state or BALOOT_STATE is required')
raw = read(a.expected_locks)
if raw is None:
    p.error('captured lock snapshot is missing')
Locks(a.locks, time.time(), [], lambda n: None, lambda s: True).bind(
    a.slice_id, a.pr, state=a.state, task_generation=a.task_generation,
    packet_sha256=a.packet_sha256, expected_rows=json.loads(raw))
