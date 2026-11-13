#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# ROOTFIX6-A second SCOPE_UPDATE_REQUIRED: the stab-001a workflow is registered in scripts/ci-execution-plan.json and mirrored in
# scripts/ci-parity.sh; repo rules require both to change with a registered workflow. Add them (and the plan test) to A.
import os, glob
S = "/home/khalid/work/baloot-autopilot3/baloot-state"; Q = S + "/priority-queue"
OLD = "  NOT here (slice B): routing the qualification entry point through the script, ci-execution-plan, ci-parity.sh, README.\n"
NEW = ("  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs and scripts/ci-parity.sh (the stab-001a workflow is registered\n"
       "  there and mirrored in ci-parity.sh; repository rules require them to change with it — for this step only).\n"
       "  NOT here (slice B): routing the qualification entry point through the script, README.\n"
       "CORRECTION 2 (supervisor 22:30Z): second SCOPE_UPDATE_REQUIRED (execution plan + ci-parity mirror) accepted; the paths above are the agreed adjustment.\n")
reqs = [f for f in glob.glob(Q + "/00-requeued-*.md") if "ROOTFIX6-A" in open(f).read()]
main = Q + "/02-1665-A.md"
src = main if os.path.exists(main) else (reqs[0] if reqs else None)
if src is None:
    raise SystemExit("no ROOTFIX6-A packet in the queue (claimed?); rebuild needed")
t = open(src).read()
for f in reqs:
    os.remove(f); print("removed", f)
if "CORRECTION 2" not in t:
    assert t.count(OLD) == 1
    t = t.replace(OLD, NEW)
open(main + ".tmp", "w").write(t); os.replace(main + ".tmp", main)
b = Q + "/03-1665-B.md"; bt = open(b).read()
bt = bt.replace("scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs, ", "scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs (only if the routing needs them; the step registration shipped in A), ", 1)
open(b + ".tmp", "w").write(bt); os.replace(b + ".tmp", b)
print("ok")
