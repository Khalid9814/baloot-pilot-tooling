#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# B3 (3 lanes) violates lesson 131 (max 2 lanes per CI-lane-move slice) — the agent's NO_TASK was right. Split into B3a / B3b.
import os, glob, time
S = "/home/khalid/work/baloot-autopilot3/baloot-state"; DQ = S + "/dedicated-queue"
time.sleep(45)  # let prep7 re-queue the killed attempt
for f in glob.glob(DQ + "/*.md") + glob.glob(S + "/priority-queue/00-*.md"):
    if "TASK_CODE: CI-READY-2-P1B3" in open(f).read():
        os.remove(f)
src = open(S + "/priority-task.taken-11100442.md").read()
def mk(code, lanes, wfs, gate, extra, nxt):
    t = src
    t = t.replace("TASK_CODE: CI-READY-2-P1B3", f"TASK_CODE: {code}")
    t = t.replace("GATE-TASK-MERGED: CI-READY-2-P1B2C", f"GATE-TASK-MERGED: {gate}")
    t = t.replace("WORK_BRANCH: codex/impl-ci-ready-2-p1b3", f"WORK_BRANCH: codex/impl-{code.lower()}")
    t = t.replace("(CI-READY-2-P1B3)", f"({code})")
    head = (f"SPLIT (supervisor 2026-11-10, lesson 131 = max 2 lanes per slice; the B3 agent's NO_TASK was correct): this slice moves ONLY: {lanes}.\n"
            f"  .github files in scope: .github/workflows/ci-ready.yml (caller jobs for these lanes only), {wfs}; plus their pinning tests/plan entries.\n"
            f"{extra}NEXT_TASK: {nxt}\n")
    t = t.replace("TASK_TITLE:", head + "TASK_TITLE:", 1)
    return t
A = mk("CI-READY-2-P1B3A", "chaos + governance lanes",
       ".github/workflows/api-idempotency-protocol-chaos-ci.yml, .github/workflows/baloot-governance-ci.yml",
       "CI-READY-2-P1B2C",
       "  NOT here: STAB-001A (slice B3b), and NOT the ruleset context change (done by the owner at B3b's merge).\n"
       "  STACK: ci-ready.yml shared with #1696 (registered, #1527 c6759053403).\n", "CI-READY-2-P1B3B")
B = mk("CI-READY-2-P1B3B", "STAB-001A lane", ".github/workflows/stab-001a-qualification-ci.yml",
       "CI-READY-2-P1B3A ROOTFIX6-B",
       "  Starts after ROOTFIX6-B (#1701) merged, so the routed STAB entry point is the base; keep it intact.\n"
       "  At merge of THIS slice the owner changes ruleset 18533694 required context game-protocol-contract-index -> classifier (tell the supervisor).\n", "none")
open(DQ + "/08-1688-B3a.md", "w").write(A)
open(DQ + "/09-1688-B3b.md", "w").write(B)
pre = S + "/owner-preapproved-github.tsv"; t = open(pre).read()
L = "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6752790322"
add = ""
if "\nCI-READY-2-P1B3A\t" not in t:
    add += f"CI-READY-2-P1B3A\t.github/workflows/ci-ready.yml,.github/workflows/api-idempotency-protocol-chaos-ci.yml,.github/workflows/baloot-governance-ci.yml\t{L}\n"
if "\nCI-READY-2-P1B3B\t" not in t:
    add += f"CI-READY-2-P1B3B\t.github/workflows/ci-ready.yml,.github/workflows/stab-001a-qualification-ci.yml\t{L}\n"
open(pre + ".tmp", "w").write(t + add); os.replace(pre + ".tmp", pre)
print("split", sorted(os.listdir(DQ)))
