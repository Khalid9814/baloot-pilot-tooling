# PRIORITY TASK — Fix the STAB-001A qualification responder payload mappings (FLAKY-TRIAGE-1 follow-up 4)
TASK_CODE: FLAKY-FIX-2
TASK_TITLE: Fix the STAB-001A qualification responder payload mappings
Decision: AGENTS.md Root-Cause Fixes; defect established in docs/qa/flaky-triage-2026-11-10.md section 4 (merged #1699): nested {action:...} option payloads vs the flat game-protocol contracts (packages/game-protocol/src/payloads.ts). Implement its "Follow-up packet — qualification responder payload mappings" exactly. The stall cause itself is NOT established: do not claim it fixed; add the diagnostics the record lists if they fit in scope.
WORK_BRANCH: codex/impl-flaky-fix-2
EXPECTED_FILES: apps/api/qualification/stab-001a/two-process-fixture.mjs (cannot grow: 1,357 lines; extract), apps/api/qualification/stab-001a/two-process-fixture-responder.mjs (NEW, <= 600 lines), and only if needed for a deterministic regression apps/api/qualification/stab-001a/stab-001a-qualification.qual-spec.ts (<= 600 lines). CI consumer: the existing stab-001a-qualification-heavy vitest command must discover any new test (or put it in the existing qual spec).
RISK: HIGH (qualification confidence in server/runtime flow). No game-rule, server, protocol or production change; payloads must match the existing protocol contracts exactly.
SAFETY_CHECK: only EXPECTED_FILES; stateVersion checks, responder lifecycle, retry classification and server-owned outcomes retained; no test weakened.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
LIBRARY-FIRST: record LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
VERIFICATION: the named regression red-before/green-after (show both); the CI consumer command; npm run lint; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate; full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: CI/test harness fix only.
COMMIT MESSAGE: fix(qualification): send flat protocol payloads from the STAB-001A responder (FLAKY-FIX-2)
PR: draft; title "fix(FLAKY-FIX-2): STAB-001A qualification responder payload mappings".
