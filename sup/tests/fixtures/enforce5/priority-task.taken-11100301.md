# PRIORITY TASK — Root-cause the four CI flakes of 2026-11-10 (investigation record; fixes are follow-up tasks)
TASK_CODE: FLAKY-TRIAGE-1
TASK_TITLE: Root-cause the four CI flakes seen on 2026-11-10
ISSUE_NUMBER: 1527
Decision: AGENTS.md Root-Cause Fixes item 3 ("Flake" is not a root cause; one controlled rerun allowed; a green rerun does not prove root cause)
  + CI gates "Controlled reruns". Evidence list: baloot-state/flaky-followups.md (pilot) — each failed attempt, then a passing same-head rerun:
  1. governance-validators scripts/ci-parity-report-gates.lifecycle.test.mjs:175 "outer cancellation left the helper runner's private directory" (run 42726473789 attempt 1).
  2. sec04-private-delivery-r-lane Vitest exit 1 (run 42740512738 attempt 1).
  3. rule-engine-bootstrap packages/rule-engine/test/bot-level-policies.test.mjs file-level 'test failed' at 1:1 after 1.8 s, no failing subtest (run 42744455045 attempt 1).
  4. STAB-001A qualification heavy: "A18.1 match made no progress within its watchdog (ROOM_STOPPED)" with runtime_coordination_lease.transaction_failed (run 42742705597 attempt 1).
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-flaky-triage-1
SCOPE OF THIS TASK: INVESTIGATE ALL FOUR; CHANGE NO CODE. Read the attempt-1 logs (gh run view <id> --attempt 1 --log-failed), reproduce locally where
  possible (loop the test N times, add CPU/IO load), and write docs/qa/flaky-triage-2026-11-10.md (NEW, <= 600 lines): per flake -> root cause with
  evidence (file:line, mechanism, reproduction command + result), or NOT REPRODUCED with what was tried; then, per established cause, a ready
  follow-up packet section: exact EXPECTED_FILES (incl. the CI consumer of any new test, file-size limits: bot-level-policies.test.mjs is 1,703 lines and
  the R-lane spec 597, so name the extraction path), risk (product/runtime causes are HIGH), and the regression that must fail before the fix.
  Never propose skipping, retry-wrapping, quarantining or widening a timeout without the mechanism (AGENTS.md).
EXPECTED_FILES: docs/qa/flaky-triage-2026-11-10.md (NEW). Nothing else.
DRY RUN (22:5xZ... 2026-11-10 02:58Z): the fix part had no knowable exact scope -> moved to follow-up tasks derived from this record.
LIBRARY-FIRST: record LIBRARY_ADMISSION per rules/library-docs.md before the first edit (node:test / vitest APIs used).
SAFETY_CHECK: documentation only; no code, test, workflow or package change.
VERIFICATION: npm run lint; git diff --check origin/main; every reproduction command quoted with its result.
  npm run lint; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: internal QA record.
MERGE POLICY: standing authorization via the merge gate. Risk LOW-documentation, but its findings steer HIGH fixes: full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: docs(qa): root-cause record for the 2026-11-10 CI flakes (FLAKY-TRIAGE-1)
PR: draft; title "docs(FLAKY-TRIAGE-1): root-cause record for the 2026-11-10 CI flakes".
