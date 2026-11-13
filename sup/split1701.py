#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# #1701 (ROOTFIX6-B) hit the 5-round limit (lesson 132). Progress was real (config loads, 11 cases run) but the routed lane is red (5 A06 failures,
# cause unknown). Cut by verifiability: B1 = the fixture/verifier infrastructure WITHOUT switching the CI lane (green, provable now);
# B2 = root-cause the A06 failures inside the isolated fixture, then switch the lane (needs a green end-to-end run).
import os, subprocess, hashlib
D = "/home/khalid/work/baloot-autopilot3"; S = D + "/baloot-state"; repo = "/home/khalid/work/baloot-platform"
subprocess.run(["git", "-C", repo, "fetch", "-q", "origin", "main", "pull/1701/head:refs/remotes/pr/1701"], check=True)
diff = subprocess.run(["git", "-C", repo, "diff", "origin/main...pr/1701"], capture_output=True, check=True).stdout
os.makedirs(S + "/split-1701", exist_ok=True)
SRC = S + "/split-1701/pr1701-full-616187ee.diff"; open(SRC, "wb").write(diff); SHA = hashlib.sha256(diff).hexdigest()
def w(p, t): open(p + ".tmp", "w").write(t); os.replace(p + ".tmp", p)
w(S + "/split-1701.md", f"""# #1701 split (owner rule «الحد من الان 5 جولات ثم تقسيم», lesson 132; checkpoint 2026-11-10 06:50Z)
Progress was real (Vitest config loads in the read-only fixture via --configLoader, migrations apply, all 11 cases run) but the routed
qualification lane is red: 5 A06 failures, root cause not established (review 06:39Z). Cut by what can be proven green now:
  B1 ROOTFIX6-B1: fixture/verifier infrastructure only — runner TCP listener, per-run database, migrations, --configLoader + run-local cache dirs,
     shell-quote verifier, their tests — WITHOUT switching the CI qualification lane (the workflow keeps today's entry point).
  B2 ROOTFIX6-B2: root-cause the 5 A06 failures inside the isolated fixture (fixture-caused vs pre-existing), fix in scope, then switch the lane;
     requires a green end-to-end run of the real spec in the fixture (command, exit 0, 11/11) in the PR body.
Source: {SRC} (sha256 {SHA}). Every #1701 finding is carried into both packets. #1701 closed as superseded (branch kept).
""")
common = f"""ISSUE_NUMBER: 1527
Decision: owner split rule (lesson 132); split-1701.md; scope records #1527 c6757338595, c6758173851; owner .github pre-approval c6752790322 (stab-001a path).
BASE_BRANCH: main (fresh)
SOURCE MATERIAL (read-only; reuse what is sound): {SRC} (sha256 {SHA}) plus EVERY #1701 finding (gh pr view 1701 --comments; baloot-state/guidance-used-1701-*;
  baloot-state/evidence-1701.md), especially: --configLoader runner (verified), run-local cache dirs with docs receipts, shell-quote instead of regex
  (Library-First P1), stubs cannot prove the real lane (lesson 22), PR body must state the real pushed state.
LIBRARY-FIRST: LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI fixture internals.
MERGE POLICY: standing authorization via the merge gate (+ owner pre-approved stab-001a .github path where touched).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
"""
Q = S + "/priority-queue"
w(S + "/dryrun/03-1701-B1.md", f"""# PRIORITY TASK — Isolated PostgreSQL fixture infrastructure for the qualification lane, lane unchanged (slice B1 of #1701)
TASK_CODE: ROOTFIX6-B1
TASK_TITLE: Isolated PostgreSQL fixture infrastructure for the qualification lane (lane unchanged)
WORK_BRANCH: codex/impl-rootfix6-b1
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh, scripts/ci-postgres-fixture-isolation.test.mjs, scripts/ci-parity-report-gates.fixture-isolation.mjs,
  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs (only if needed), each <= 600 lines; scripts/ci-parity.sh net-zero.
  NOT .github/workflows/stab-001a-qualification-ci.yml (the CI lane keeps today's entry point; that switch is B2).
SAFETY_CHECK: only EXPECTED_FILES; the qualification lane's CI behaviour unchanged; no test weakened; fail closed.
VERIFICATION: node --test of every changed test; the fixture starts PostgreSQL over loopback TCP with a per-run database and applied migrations, and
  `vitest list` of the qualification spec runs inside it with --configLoader runner (command + output in the PR body); npm run lint; git diff --check origin/main.
{common}COMMIT MESSAGE: ci: isolated postgresql fixture infrastructure for the qualification lane (ROOTFIX6-B1)
PR: draft; title "ci(ROOTFIX6-B1): isolated PostgreSQL fixture infrastructure (lane unchanged)".
NEXT_TASK: ROOTFIX6-B2.
""")
w(S + "/dryrun/04-1701-B2.md", f"""# PRIORITY TASK — Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it (slice B2 of #1701)
GATE-TASK-MERGED: ROOTFIX6-B1
TASK_CODE: ROOTFIX6-B2
TASK_TITLE: Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it
WORK_BRANCH: codex/impl-rootfix6-b2
FIRST: run the real qualification spec in the fixture and in today's (non-isolated) lane on the same main SHA; for each of the 5 A06 failures
  establish fixture-caused vs pre-existing with evidence (file:line, mechanism). Pre-existing product/runtime causes -> stop and report (HIGH, separate task);
  fixture-caused -> fix in scope.
EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (route the entry point only; owner pre-approved path), scripts/ci-parity.sh (net-zero),
  scripts/ci-postgres-fixture-isolation.sh and its test, scripts/ci-parity-report-gates.fixture-isolation.mjs; each <= 600 lines.
PROOF REQUIRED: the real spec green end to end inside the fixture with the CI command (command, exit 0, 11/11 cases) in the PR body.
SAFETY_CHECK: only EXPECTED_FILES; read-only mount kept; no case skipped or weakened; no product/runtime change.
VERIFICATION: as PROOF REQUIRED + node --test of changed tests; npm run lint; git diff --check origin/main.
{common}COMMIT MESSAGE: ci: run the qualification lane in the isolated postgresql fixture (ROOTFIX6-B2)
PR: draft; title "ci(ROOTFIX6-B2): route the qualification lane through the isolated fixture".
NEXT_TASK: none.
""")
t = open(S + "/owner-preapproved-github.tsv").read()
L = "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6752790322"
if "\nROOTFIX6-B2\t" not in t:
    t += f"ROOTFIX6-B2\t.github/workflows/stab-001a-qualification-ci.yml\t{L}\n"
    open(S + "/owner-preapproved-github.tsv.tmp", "w").write(t); os.replace(S + "/owner-preapproved-github.tsv.tmp", S + "/owner-preapproved-github.tsv")
os.replace(S + "/ESCALATE-1701", S + "/ESCALATE-1701.handled-split-0655")
print(SHA)
