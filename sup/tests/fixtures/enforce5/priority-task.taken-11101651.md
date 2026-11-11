# PRIORITY TASK — Route the STAB-001A qualification lane through the isolated fixture (ROOTFIX6-B2B, slice 2 of #1706 split)
GATE-TASK-MERGED: ROOTFIX6-B2A
TASK_CODE: ROOTFIX6-B2B
TASK_TITLE: STAB-001A qualification lane runs through the isolated PostgreSQL fixture
Decision: owner limit rule (lesson 132); split record baloot-state/split-1706.md; scope records #1527 c6763016147 and c6769325613; .github pre-approval #1527 c6752790322 (same stab-001a-qualification-ci.yml as the approved ROOTFIX6-B2 row). Start from the routing part of baloot-state/split-1706/pr1706-full-883d6a99.diff, keeping its stub argv probes and failure injection (review findings) as regression tests.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh, after B2A)
WORK_BRANCH: codex/impl-rootfix6-b2b
EXPECTED_FILES:
- .github/workflows/stab-001a-qualification-ci.yml
- scripts/ci-execution-plan.json
- scripts/ci-execution-plan.test.mjs
- scripts/ci-parity-report-gates.fixture-isolation.mjs
- scripts/ci-parity-report-gates.workflow-coverage.mjs
- scripts/ci-parity-report-gates.workflow.test.mjs
- scripts/ci-parity-report-gates.lifecycle.test.mjs
- scripts/ci-parity.sh
- scripts/ci-postgres-fixture-isolation.sh (ONLY: map the linked worktree's Git metadata read-only into the fixture namespace; scope record #1527, 2026-11-10; add a linked-worktree regression to scripts/ci-postgres-fixture-isolation.test.mjs is NOT allowed — put the regression in the existing fixture-isolation consumer test listed above)
REQUIRED PROPERTIES: (1) the qualification lane runs THROUGH the fixture (migration + the exact qualification spec), and a failure of either fails the lane; (2) the lifecycle test "all runner lanes use a disposable worktree and leave the checkout byte-identical" still observes stab-001a-qualification RUN — it is never stubbed or skipped away (the #1706 round-5 failure on GitHub governance-validators); (3) no timeout raised; no assertion weakened; (4) the pinned contract bundle passes twice in a row.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit.
SAFETY_CHECK: only EXPECTED_FILES; .github change limited to the approved workflow.
VERIFICATION: node --test on every EXPECTED test file; npm run test:verifier-targets (the governance-validators consumer); the qualification lane locally through the fixture; npm run lint; git diff --check origin/main.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
COMMIT MESSAGE: ci(stab-001a): run qualification through the isolated PostgreSQL fixture (ROOTFIX6-B2B)
PR: draft; title "ci(ROOTFIX6-B2B): run qualification in isolated PostgreSQL fixture". Body: "Slice 2 of the #1706 split; supersedes #1706".
MERGE POLICY: standing authorization via the merge gate; .github approval via the pre-approval row.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: CI harness only.
