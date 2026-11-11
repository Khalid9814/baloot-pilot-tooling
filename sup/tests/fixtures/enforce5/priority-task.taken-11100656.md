# PRIORITY TASK — Isolated PostgreSQL fixture infrastructure for the qualification lane, lane unchanged (slice B1 of #1701)
TASK_CODE: ROOTFIX6-B1
TASK_TITLE: Isolated PostgreSQL fixture infrastructure for the qualification lane (lane unchanged)
WORK_BRANCH: codex/impl-rootfix6-b1
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh, scripts/ci-postgres-fixture-isolation.test.mjs, scripts/ci-parity-report-gates.fixture-isolation.mjs,
  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs (only if needed), each <= 600 lines; scripts/ci-parity.sh net-zero.
  NOT .github/workflows/stab-001a-qualification-ci.yml (the CI lane keeps today's entry point; that switch is B2).
SAFETY_CHECK: only EXPECTED_FILES; the qualification lane's CI behaviour unchanged; no test weakened; fail closed.
VERIFICATION: node --test of every changed test; the fixture starts PostgreSQL over loopback TCP with a per-run database and applied migrations, and
  `vitest list` of the qualification spec runs inside it with --configLoader runner (command + output in the PR body); npm run lint; git diff --check origin/main.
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
COMMIT MESSAGE: ci: isolated postgresql fixture infrastructure for the qualification lane (ROOTFIX6-B1)
PR: draft; title "ci(ROOTFIX6-B1): isolated PostgreSQL fixture infrastructure (lane unchanged)".
NEXT_TASK: ROOTFIX6-B2.
