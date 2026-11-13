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
D = "/home/khalid/work/baloot-autopilot3"; S = D + "/baloot-state"
L = "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6752790322"
W = ".github/workflows/"
rows = [
    ("CI-READY-2-P1B2A", ["ci-ready.yml", "otp-attempt-budget-real-postgres-ci.yml", "p0-gameplay-recovery-real-postgres-e2e-ci.yml"]),
    ("CI-READY-2-P1B2B", ["ci-ready.yml", "prisma-bot-runtime-recovery-real-postgres-ci.yml", "rec-01a-real-postgres-ci.yml"]),
    ("CI-READY-2-P1B2C", ["ci-ready.yml", "sec04-private-delivery-u-aggregation-ci.yml"]),
    ("CI-READY-2-P1B3", ["ci-ready.yml", "api-idempotency-protocol-chaos-ci.yml", "stab-001a-qualification-ci.yml", "baloot-governance-ci.yml"]),
    ("ROOTFIX6-B", ["stab-001a-qualification-ci.yml"]),
]
t = "# CODE<TAB>allowed .github paths<TAB>owner link (lesson 133; only the owner adds rows)\n" + "".join(
    f"{c}\t{','.join(W + p for p in ps)}\t{L}\n" for c, ps in rows)
open(S + "/owner-preapproved-github.tsv.tmp", "w").write(t)
os.replace(S + "/owner-preapproved-github.tsv.tmp", S + "/owner-preapproved-github.tsv")

p = D + "/baloot.sh"; b = open(p).read()
a = 'bash "$D/sup/light-gate-sync.sh"  # lesson 110\n'
assert b.count(a) == 1
b = b.replace(a, a + 'bash "$D/sup/preapproved-github.sh"  # lesson 133: bounded owner pre-approval of .github diffs\n')
open(p + ".tmp", "w").write(b); os.chmod(p + ".tmp", os.stat(p).st_mode); os.replace(p + ".tmp", p)
os.chmod(D + "/sup/preapproved-github.sh", 0o755)

with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
133. **(2026-11-09, owner «معتمد مقدما ... اهم شي الشغل لا يوقف» for the split slices' .github diffs, #1527 c6752790322)** Class: an owner
    approval that exists but lives only in chat makes the merge slot wait for the supervisor to be awake. Rule: a bounded owner pre-approval is
    a table (baloot-state/owner-preapproved-github.tsv: task code -> allowed .github paths -> owner link; only the owner's words add rows), and
    sup/preapproved-github.sh (run by the merge slot before it chooses) records the exact-head sha256 through approve-github.sh when the PR
    title carries the code and every changed .github path is in the list; any other path is logged and left for the owner. No other gate changes.
""")
print("ok")
