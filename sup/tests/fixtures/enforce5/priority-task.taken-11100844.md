# PRIORITY TASK — Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it (slice B2 of #1701)
REQUEUED: 1
GATE-TASK-MERGED: ROOTFIX6-B1
TASK_CODE: ROOTFIX6-B2
TASK_TITLE: Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it
WORK_BRANCH: codex/impl-rootfix6-b2
FIRST: run the real qualification spec in the fixture and in today's (non-isolated) lane on the same main SHA; for each of the 5 A06 failures
  establish fixture-caused vs pre-existing with evidence (file:line, mechanism). Pre-existing product/runtime causes -> stop and report (HIGH, separate task);
  fixture-caused -> fix in scope.
EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (route the entry point only; owner pre-approved path), scripts/ci-parity.sh (NO net growth; the 600-line cap is for new files only),
  scripts/ci-postgres-fixture-isolation.sh and its test, scripts/ci-parity-report-gates.fixture-isolation.mjs,
  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs, scripts/ci-parity-report-gates.workflow-coverage.mjs (routed command + pins only; #1527 c6761128154).
PROOF REQUIRED: the real spec green end to end inside the fixture with the CI command (command, exit 0, 11/11 cases) in the PR body.
SAFETY_CHECK: only EXPECTED_FILES; read-only mount kept; no case skipped or weakened; no product/runtime change.
VERIFICATION: as PROOF REQUIRED + node --test of changed tests; npm run lint; git diff --check origin/main.
ISSUE_NUMBER: 1527
Decision: owner split rule (lesson 132); split-1701.md; scope records #1527 c6757338595, c6758173851; owner .github pre-approval c6752790322 (stab-001a path).
BASE_BRANCH: main (fresh)
SOURCE MATERIAL (read-only; reuse what is sound): /home/khalid/work/baloot-autopilot3/baloot-state/split-1701/pr1701-full-616187ee.diff (sha256 99b02b5853a450144cdd2fad6b578fd63a9309fef39a8ff04706a7912fcde27c) plus EVERY #1701 finding (gh pr view 1701 --comments; baloot-state/guidance-used-1701-*;
  baloot-state/evidence-1701.md), especially: --configLoader runner (verified), run-local cache dirs with docs receipts, shell-quote instead of regex
  (Library-First P1), stubs cannot prove the real lane (lesson 22), PR body must state the real pushed state.
LIBRARY-FIRST: LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI fixture internals.
MERGE POLICY: standing authorization via the merge gate (+ owner pre-approved stab-001a .github path where touched).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: ci: run the qualification lane in the isolated postgresql fixture (ROOTFIX6-B2)
PR: draft; title "ci(ROOTFIX6-B2): route the qualification lane through the isolated fixture".
NEXT_TASK: none.
