#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Split #1665 (owner: «نكمل جولة 1665 بعدها اذا ماضبط يقسم» + lesson 132 limit 5 -> split) into A (script+tests) and B (CI wiring).
import os, subprocess, hashlib
D = "/home/khalid/work/baloot-autopilot3"; S = D + "/baloot-state"; R = D + "/baloot-runs/main-baseline/repo"
os.makedirs(S + "/split-1665", exist_ok=True)
diff = subprocess.run(["git", "-C", R, "diff", "origin/main...pr1665"], capture_output=True, check=True).stdout
SRC = S + "/split-1665/pr1665-full-653f2767.diff"
open(SRC, "wb").write(diff)
SHA = hashlib.sha256(diff).hexdigest()

def w(path, text):
    tmp = path + ".tmp"; open(tmp, "w").write(text); os.replace(tmp, path)

w(S + "/split-1665.md", f"""# #1665 split (owner 2026-11-09 «نكمل جولة 1665 بعدها اذا ماضبط يقسم» + «الحد من الان 5 جولات ثم تقسيم», lesson 132)
Reason: 25 fix rounds; the extra round ended with auto-review CHANGES on 653f2767 (FILE_SIZE_NEW_OVER_BUDGET workflow-coverage.mjs 602 > 600).
Slices (sequential):
  A ROOTFIX6-A: scripts/ci-postgres-fixture-isolation.sh + scripts/ci-postgres-fixture-isolation.test.mjs only (no workflow, no wiring)
  B ROOTFIX6-B: CI wiring (stab-001a workflow bubblewrap+sysctl step, ci-execution-plan, ci-parity, workflow-coverage <=600 lines, README) +
    the follow-up thread PRRT_kwDOSYPzxs60Zu-s (qualification entry point through the script). Replaces priority-queue/02-followup-pr1665-*.
.github: the owner's approval for #1665 (sha256 84dbd93b, c6752436931) covers exactly the bubblewrap step + sysctl line; B carries the SAME
  .github hunk, and the supervisor re-records it for B's head with approve-github.sh only if the .github diff sha256 is identical; otherwise the owner approves again.
Size: A is ~1133 counted lines (one 533-line script + its 600-line test, not separable); the lesson-105 exemption of #1665 moves to A's branch.
Source: {SRC} (sha256 {SHA}). #1665 closed as superseded (branch kept).
""")

COMMON = f"""ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «نكمل جولة 1665 بعدها اذا ماضبط يقسم» and «الحد من الان 5 جولات ثم تقسيم» (lesson 132); record baloot-state/split-1665.md
BASE_BRANCH: main (fresh).
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly): {SRC} (sha256 {SHA})
  plus EVERY review finding #1665 received (gh pr view 1665 --comments; baloot-state/guidance-used-1665-*; baloot-state/evidence-1665.md).
  The latest: `npm run verify:file-size-budget` failed with FILE_SIZE_NEW_OVER_BUDGET scripts/ci-parity-report-gates.workflow-coverage.mjs 602 > 600.
LIBRARY-FIRST: record LIBRARY_ADMISSION before the first edit; parse YAML/JSON with the installed libraries, never regex.
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
VERIFICATION: node --test of every changed test file; npm run verify:file-size-budget; npm run lint; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate (+ owner .github approval where .github changes).
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
"""

w(S + "/priority-queue/02-1665-A.md", f"""# PRIORITY TASK — Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)
TASK_CODE: ROOTFIX6-A
TASK_TITLE: Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)
WORK_BRANCH: codex/impl-rootfix6-a
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh (NEW), scripts/ci-postgres-fixture-isolation.test.mjs (NEW). Nothing else:
  no workflow, no ci-parity, no execution plan, no README (slice B wires it). Each file at most 600 lines.
{COMMON}README_IMPACT: NONE. README_IMPACT_REASON: new unwired script and its tests; README changes ship with the wiring in slice B.
COMMIT MESSAGE: ci: add isolated disposable postgresql fixture script (ROOTFIX6-A)
PR: draft; title "ci(ROOTFIX6-A): Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)".
NEXT_TASK: ROOTFIX6-B.
""")
w(S + "/priority-queue/03-1665-B.md", f"""# PRIORITY TASK — Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)
GATE-TASK-MERGED: ROOTFIX6-A
TASK_CODE: ROOTFIX6-B
TASK_TITLE: Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)
WORK_BRANCH: codex/impl-rootfix6-b
EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (ONLY the owner-approved step: install bubblewrap, the line
  `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, verify bwrap 0.9.0, bwrap smoke run, node --test of the fixture test — byte-identical
  to #1665's approved hunk), scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs, scripts/ci-parity-report-gates.workflow-coverage.mjs
  (must stay <= 600 lines: move code into an existing helper or trim, do not grow it), scripts/ci-parity-report-gates.workflow.test.mjs, scripts/ci-parity.sh, README.md.
ALSO: follow-up thread PRRT_kwDOSYPzxs60Zu-s — the qualification entry point runs through scripts/ci-postgres-fixture-isolation.sh.
OWNER-RESERVED: `.github` — the owner approved exactly the #1665 hunk (sha256 84dbd93b…, #1665 c6752436931). Any other .github byte needs a new owner approval.
{COMMON}README_IMPACT: UPDATE_REQUIRED. README_IMPACT_REASON: the qualification lane's PostgreSQL fixture changes (as #1665's README lines).
COMMIT MESSAGE: ci: run the qualification lane through the isolated postgresql fixture (ROOTFIX6-B)
PR: draft; title "ci(ROOTFIX6-B): Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)".
NEXT_TASK: none.
""")
os.remove(S + "/priority-queue/02-followup-pr1665-qualification-workflow-wiring.md")
with open(D + "/size-exempt-branches.txt", "a") as f:
    f.write("codex/impl-rootfix6-a\n")
os.replace(S + "/ESCALATE-1665", S + "/ESCALATE-1665.handled-split-2205")
print(SHA, sorted(os.listdir(S + "/priority-queue")))
