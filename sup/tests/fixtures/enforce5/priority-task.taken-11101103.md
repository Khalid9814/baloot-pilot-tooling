# PRIORITY TASK — Fix the ci-parity runner-temp cleanup ownership race (FLAKY-TRIAGE-1 follow-up 1)
ORDER (#1527 c6765640916): runs BEFORE ROOTFIX6-B2 (#1706 is held until this merges; intended overlap on scripts/ci-parity.sh registered as stack [1706]). Base on fresh main, not on #1706.
TASK_CODE: FLAKY-FIX-1
TASK_TITLE: Fix the ci-parity runner-temp cleanup ownership race
Decision: AGENTS.md Root-Cause Fixes; root cause established in docs/qa/flaky-triage-2026-11-10.md section 1 (merged #1699). Implement its "Follow-up packet — cleanup ownership race" exactly.
WORK_BRANCH: codex/impl-flaky-fix-1
EXPECTED_FILES: scripts/ci-parity.sh only (stay <= its current line count; net-zero growth). Existing regression in scripts/ci-parity-report-gates.lifecycle.test.mjs is the CI consumer (governance-validators -> npm run test:verifier-targets); do not grow that test file.
FIX BOUNDARY: keep ownership and cleanup when mkdir created this unique, previously absent path but was interrupted before reporting success; keep refusing to claim/remove a path that pre-existed the run.
SAFETY_CHECK: only EXPECTED_FILES; no test weakened; fail-closed preserved.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
LIBRARY-FIRST: record LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
VERIFICATION: the named regression red-before/green-after (show both); the CI consumer command; npm run lint; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate; full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: CI/test harness fix only.
COMMIT MESSAGE: fix(ci-parity): keep cleanup ownership of an interrupted runner-temp mkdir (FLAKY-FIX-1)
PR: draft; title "fix(FLAKY-FIX-1): ci-parity runner-temp cleanup ownership race".
