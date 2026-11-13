#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
D = "/home/khalid/work/baloot-autopilot3"; p = D + "/watchdog.py"; b = open(p).read()
a = '    sev = "CRIT" if (rev >= lim or n24 >= lim) else "WARN"'
n = ('    # lesson 138: the split decision uses the SAME counter as prep.sh (fixcount-<pr> minus owner-continue-<pr>), not review events or a 24h\n'
     '    # window (#1692 got a SPLIT CRIT at 4 rounds because 3 pre-review blocks + 2 CHANGES counted as 5 "review cycles").\n'
     '    try:\n        fc = int(open(os.path.join(S, f"fixcount-{pr}")).read().strip() or 0)\n    except Exception:\n        fc = 0\n'
     '    try:\n        oc = int(open(os.path.join(S, f"owner-continue-{pr}")).read().strip() or 0)\n    except Exception:\n        oc = 0\n'
     '    sev = "CRIT" if (fc - oc) >= lim else "WARN"')
assert b.count(a) == 1
b = b.replace(a, n)
a2 = 'alerts[f"cycling-{pr}"] = (sev, f"PR #{pr}: {n24} fix rounds in 24h ('
assert b.count(a2) == 1
b = b.replace(a2, 'alerts[f"cycling-{pr}"] = (sev, f"PR #{pr}: rounds {fc - oc}/{lim} since last owner decision; {n24} fix rounds in 24h (')
open(p + ".tmp", "w").write(b); os.replace(p + ".tmp", p)
with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
138. **(2026-11-09 22:47Z, watchdog SPLIT CRIT for #1692 at 4 fix rounds)** Class: lesson 132 made the LIMIT a single decision point but
    left two different COUNTERS (prep.sh: fixcount-<pr> minus owner-continue-<pr>; watchdog: review events incl. pre-review blocks, 24h window),
    so the watchdog demanded a split the owner rule had not reached. Rule: the split decision everywhere = fixcount-<pr> - owner-continue-<pr>
    >= fix-round-limit; review-event counts are shown as information only.
""")
print("ok")
