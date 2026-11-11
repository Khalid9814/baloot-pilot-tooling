# PRIORITY TASK (owner 2026-11-08: #1684 merged with failing chaos checks; diagnose, fix, re-verify before A2 is relied on or #1675 builds on it)
# Complete task packet (supervisor; owner-selected objective, AGENTS TASK_WORKFLOW fields)
ISSUE_NUMBER: 1527 (record the PR there and on #1684)
TASK_CODE: B029-1A2-FIX
TASK_TITLE: Make the STAB storage receipt verifier and its workflow test pass in every job that runs them
BASE_BRANCH: main (contains #1684 = 656e7fd2)
WORK_BRANCH: the branch this pilot checkout is on (pilot-created codex/autopilot-*; that is the authorized WORK_BRANCH for this task)
EXPECTED_FILES:
- scripts/ci-parity-stab-storage.sh
- scripts/ci-parity-report-gates.workflow.test.mjs
- scripts/ci-parity-report-gates.test-runtime.mjs (only if the shared test helper needs the change)
Anything else (package.json, any lockfile, .github/**) is owner-reserved: if the root fix needs it, stop with STATE: SCOPE_UPDATE_REQUIRED and the exact proposed diff; do not work around it.
SAFETY_CHECK: no runtime (apps/**, packages/**), rules, migration, package, lockfile or workflow file changes; the strict receipt schema
(stab-storage-proof-receipt-v1, cases_passed 8, nonce + proof sha256, extra field rejected) and the fail-closed "failed proof cannot be
masked" behaviour are unchanged or stronger; git diff --check clean; changed/staged/untracked files within EXPECTED_FILES.
VERIFICATION: node --test scripts/ci-parity-report-gates.workflow.test.mjs (exit 0) from a ROOT-ONLY install (no apps/api/node_modules)
and with apps/api installed; bash -n scripts/ci-parity-stab-storage.sh; the light gate; on GitHub: api-chaos-worker and
api-idempotency-protocol-chaos green on the PR head, stab-001a-storage receipt line with cases_passed 8.
COMMIT MESSAGE: fix(ci): resolve the STAB receipt schema library in every job that verifies receipts (B029-1A2-FIX)
PR: new draft PR; title "B029-1A2-FIX: STAB receipt verifier works in root-only jobs"; body = Summary, root cause, LIBRARY_ADMISSION (zod,
installed version, exact API, doc receipt), tests, risk notes, README_IMPACT: NONE + reason, README_FRESHNESS_STATE, links #1684 #1675 #1527.
MERGE POLICY: standing merge authorization; every reported check on the exact head must pass (no exceptions).
README_IMPACT: NONE
README_IMPACT_REASON: CI test tooling only; no README-facing command, setup or status changes.

## Diagnosis (supervisor, reproduced on main 656e7fd2)
- scripts/ci-parity-report-gates.workflow.test.mjs:582-590 runs the extracted STAB lane with a stub receipt writer, then
  `bash scripts/ci-parity-stab-storage.sh --verify-receipt ...`.
- The verifier loads zod via require.resolve('zod', { paths: [apiRoot] }) (script line 13). The chaos worker job has only root
  dependencies -> `Error: Cannot find module 'zod'` -> status 1 -> assertion fails. Same on GitHub for #1684 head 6ee31022
  (jobs 128611888313, 128613402146) and #1682.

## Required property (no test weakening, no skips)
- Verifier + test pass in every environment that runs them; the schema check stays library-based (zod, Library-First) and fails
  closed if the library genuinely cannot load.
