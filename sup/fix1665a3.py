#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Dry-run gaps for ROOTFIX6-A: ci-parity.sh is over 600 lines (no-growth rule) -> allow one extraction helper; library-admission artifact location.
import os, glob
S = "/home/khalid/work/baloot-autopilot3/baloot-state"; Q = S + "/priority-queue"
cands = [Q + "/02-1665-A.md"] + [f for f in glob.glob(Q + "/00-requeued-*.md") if "ROOTFIX6-A" in open(f).read()]
src = next((f for f in cands if os.path.exists(f)), None)
if not src:
    raise SystemExit("ROOTFIX6-A not in queue (claimed); retry later")
t = open(src).read()
ADD = ("CORRECTION 3 (supervisor, packet dry run SCOPE_GAPS): scripts/ci-parity.sh is above the 600-line budget and may not grow: make the\n"
       "  stab-001a mirror change net-zero in it, or move the touched block into ONE new helper scripts/ci-parity-stab-fixture.sh (<= 600 lines,\n"
       "  added to EXPECTED_FILES) sourced from ci-parity.sh with no net growth. scripts/ci-execution-plan.test.mjs is exactly 600 lines: no growth there either\n"
       "  (put new assertions in an existing smaller test that pins the plan, or net-zero).\n"
       "  LIBRARY_ADMISSION artifact: .autopilot/ROOTFIX6-A-libadmit.md (untracked, never committed) + repeated in the task result and the PR body.\n")
if "CORRECTION 3" not in t:
    t = t.replace("Each file at most 600 lines.\n", "Each file at most 600 lines.\n" + ADD, 1)
    assert "CORRECTION 3" in t
for f in cands[1:]:
    if os.path.exists(f): os.remove(f)
open(Q + "/02-1665-A.md.tmp", "w").write(t); os.replace(Q + "/02-1665-A.md.tmp", Q + "/02-1665-A.md")
print("ok", src)
