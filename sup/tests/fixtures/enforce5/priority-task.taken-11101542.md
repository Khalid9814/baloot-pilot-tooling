# PRIORITY TASK — Isolated PostgreSQL fixture runs in UTC (ROOTFIX6-B2A, slice 1 of #1706 split)
TASK_CODE: ROOTFIX6-B2A
TASK_TITLE: Isolated PostgreSQL fixture pins TZ=UTC and PGTZ=UTC
Decision: owner limit rule (lesson 132); split record baloot-state/split-1706.md; root cause recorded #1527 c6763016147 (the fixture's cleared environment omits TZ/PGTZ, so zone-less timestamps break A06.1-A06.5). Take ONLY the fixture timezone change and its test from baloot-state/split-1706/pr1706-full-883d6a99.diff.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-rootfix6-b2a
EXPECTED_FILES:
- scripts/ci-postgres-fixture-isolation.sh
- scripts/ci-postgres-fixture-isolation.test.mjs
REQUIRED PROPERTY: inside the fixture namespace TZ and PGTZ are UTC; a regression test removes each setting and must fail (mutation-proved); no routing, workflow or ci-parity change in this slice.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit.
SAFETY_CHECK: only EXPECTED_FILES; no test weakened.
VERIFICATION: node --test scripts/ci-postgres-fixture-isolation.test.mjs; the A06 qualification cases through the fixture locally (show 11/11); npm run lint; git diff --check origin/main.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
COMMIT MESSAGE: fix(ci): pin UTC inside the isolated PostgreSQL fixture (ROOTFIX6-B2A)
PR: draft; title "fix(ROOTFIX6-B2A): isolated PostgreSQL fixture runs in UTC". Body: "Slice 1 of the #1706 split".
MERGE POLICY: standing authorization via the merge gate.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: CI harness only.
