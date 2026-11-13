#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# One-off: record the owner-approved split of #1691 (CI-READY-2-P1B2) into B2a/B2b/B2c and queue the slices in slot 7.
import os
S = "/home/khalid/work/baloot-autopilot3/baloot-state"
SRC = S + "/split-1691/pr1691-full-fba5c9f3.diff"
SHA = "dc697fb22c791be791ea171bae8d93833a6f69bb8b1c8de237af2b3f1b0d569c"

def w(path, text):
    tmp = path + ".tmp"
    open(tmp, "w").write(text)
    os.replace(tmp, path)

w(S + "/split-1691.md", f"""# #1691 split (owner 2026-11-09 21:5xZ «نقسم», supervisor chat)
Reason: 10 fix rounds; 3 independent PASS heads each followed by a NEW distinct finding (classifier test, then Library-First P1 in a verifier);
5 lanes x (workflow + caller job + required-context job + pinning tests) in one PR = 13 files. Lesson 98 / owner checkpoint (lesson 115).
Slices (sequential, GATE-TASK-MERGED, dedicated slot 7):
  B2a CI-READY-2-P1B2A: otp + p0 lanes (establishes the per-lane caller pattern and its exact-string contract tests)
  B2b CI-READY-2-P1B2B: prisma + rec lanes (same pattern)
  B2c CI-READY-2-P1B2C: sec04 u-aggregation lane (needs checks: read) + S17a spec assertions
B3 (CI-READY-2-P1B3) now gates on CI-READY-2-P1B2C.
Each slice needs its own owner approval of its exact .github diff (sup/approve-github.sh); the #1691 approval (068bf9d5) does NOT carry over.
Source: {SRC} (sha256 {SHA}). #1691 closed as superseded (branch kept).
""")

COMMON = f"""ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «نقسم» (split #1691 = slice B2 of #1688 into B2a -> B2b -> B2c; supervisor chat, recorded in baloot-state/split-1691.md)
BASE_BRANCH: main (fresh). Each slice starts only after the previous slice merged (GATE-TASK-MERGED).
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly): {SRC} (sha256 {SHA})
  plus every review finding #1691 received (gh pr view 1691 --comments; baloot-state/guidance-used-1691-*; baloot-state/evidence-1691.md). Especially:
  - LIBRARY-FIRST (Codex P1 on #1691): contract tests parse workflows with the repository's YAML parser helper (`parseRepositoryWorkflowYaml` / the installed `yaml` package),
    never regex or hand-written scanning; record LIBRARY_ADMISSION before the first edit;
  - the contract tests assert the COMPLETE `if:` condition of each caller job, each required-context job and each moved heavy job by exact string equality,
    with negative tests (`&& false` appended / ready_caller removed / classifier failure must fail closed);
  - scripts/ci/docs-only-pr-classifier.test.mjs must pass on the head (it failed the Ready contracts job on #1691 da87ef3c);
  - put new assertions into EXISTING test files; no new apps/api *.spec.ts;
  - required context names stay exactly the same; docs-only message exactly `docs-only: skipped heavy lane by owner rule #721 c6447681111`; 007G canonical shape unchanged; fail closed.
PINNING TESTS (lesson 116): before editing, run `git grep -l <workflow file name> -- scripts apps packages` for every workflow this slice moves; every listed test file
  that asserts the moved trigger/conditions is in EXPECTED_FILES for assertions about THOSE lanes only. Do not touch other lanes' assertions.
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
OWNER-RESERVED: `.github` — the owner approves the exact final `.github` diff of THIS slice before merge (sup/approve-github.sh records it).
  Pre-review treats that approval as merge-gated, not as a pre-review blocker.
SIZE: at most ~400 changed lines of code+tests and at most 6 workflow files (pr-size.py). If you must exceed it, stop with NO_TASK and the reason.
VERIFICATION: node --test of every changed test file; the full Ready contracts command from ci-ready.yml; vitest of every changed apps/api spec;
  npm --prefix apps/api run typecheck:specs; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff of this slice.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI orchestration only; no README-facing fact.
"""

slices = [
    ("05-1691-B2a.md", "CI-READY-2-P1B2A", "CI-READY-2-P1B1", "a", "otp + p0",
     ".github/workflows/otp-attempt-budget-real-postgres-ci.yml, .github/workflows/p0-gameplay-recovery-real-postgres-e2e-ci.yml",
     "otp-attempt-budget-real-postgres, p0-real-postgres-e2e", "CI-READY-2-P1B2B"),
    ("06-1691-B2b.md", "CI-READY-2-P1B2B", "CI-READY-2-P1B2A", "b", "prisma + rec",
     ".github/workflows/prisma-bot-runtime-recovery-real-postgres-ci.yml, .github/workflows/rec-01a-real-postgres-ci.yml",
     "prisma-bot-runtime-recovery-real-postgres, rec-01a-real-postgres", "CI-READY-2-P1B2C"),
    ("07-1691-B2c.md", "CI-READY-2-P1B2C", "CI-READY-2-P1B2B", "c", "sec04 u-aggregation",
     ".github/workflows/sec04-private-delivery-u-aggregation-ci.yml, apps/api/src/db/private-delivery-room-release.ci.spec.ts (only if it pins this lane)",
     "sec04-private-delivery-u-aggregation (caller job needs permissions checks: read + contents: read)", "CI-READY-2-P1B3"),
]
for fn, code, gate, letter, lanes, wfs, ctx, nxt in slices:
    title = f"Move {lanes} real-PostgreSQL lanes to the Ready caller (slice B2{letter} of #1691)"
    w(S + "/dedicated-queue/" + fn, f"""# PRIORITY TASK — {title} (owner 2026-11-09 «نقسم»)
GATE-TASK-MERGED: {gate}
TASK_CODE: {code}
TASK_TITLE: {title}
WORK_BRANCH: codex/impl-{code.lower()}
EXPECTED_FILES: .github/workflows/ci-ready.yml (add ONLY the classifier outputs, caller jobs and required-context jobs for these lanes), {wfs},
  and the pinning tests found by git grep for these workflows (assertions for these lanes only; typically scripts/ci/ci-4x-workflow.test.mjs,
  scripts/ci/ci-cost-timeouts.test.mjs, scripts/ci/docs-only-pr-classifier.test.mjs, scripts/verify-draft-pr-workflows.test.mjs,
  scripts/status-ledger-fixtures/*.test.mjs when they pin these lanes).
LANES: {ctx}
{COMMON}COMMIT MESSAGE: ci: move {lanes} lanes to the ready caller ({code})
PR: draft; title "ci({code}): {title}" (the "({code})" in the title is required: the next slice's gate looks for it).
NEXT_TASK: {nxt}.
""")

# B3 now waits for the last B2 slice.
b3 = S + "/dedicated-queue/04-1688-B3.md"
t = open(b3).read()
t = t.replace("GATE-TASK-MERGED: CI-READY-2-P1B2\n", "GATE-TASK-MERGED: CI-READY-2-P1B2C\n", 1)
# keep the queue order: B3 must sort after the B2 slices
w(S + "/dedicated-queue/08-1688-B3.md", t)
os.remove(b3)
print(sorted(os.listdir(S + "/dedicated-queue")))
print(open(S + "/dedicated-queue/08-1688-B3.md").read().splitlines()[1])
