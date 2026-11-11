# PRIORITY TASK (owner 2026-11-08: #1684 merged with failing chaos checks; diagnose, fix, re-verify before A2 is relied on or #1675 builds on it)
ISSUE_NUMBER: 1527 (record the PR there and on #1684)
TASK_CODE: B029-1A2-FIX
TASK_TITLE: Make the STAB storage receipt verifier and its workflow test pass in every job that runs them
BASE_BRANCH: main (contains #1684 = 656e7fd2)
WORK_BRANCH: codex/b029-1a2-fix-receipt-verifier-deps
OPEN A NEW DRAFT PR. Link #1684, the supervisor correction https://github.com/Khalid9814/baloot-platform/pull/1684 (latest supervisor comment), and #1675.

## Diagnosis (supervisor, reproduced on main 656e7fd2)
- scripts/ci-parity-report-gates.workflow.test.mjs:582-590 ("local STAB proof failure cannot be masked by a passing gameplay report")
  runs the extracted STAB lane with a stub receipt writer, then `bash scripts/ci-parity-stab-storage.sh --verify-receipt ...`.
- The verifier loads zod via require.resolve('zod', { paths: [apiRoot] }). The chaos worker job (api-idempotency-protocol-chaos-ci.yml,
  "Selector and workflow mutation tests") has only root dependencies, so `Error: Cannot find module 'zod'` -> status 1 -> assertion fails.
  Same failure on GitHub for #1684 head 6ee31022 (jobs 128611888313, 128613402146) and #1682.

## Required property (choose the root fix; do not weaken the test, do not skip it)
- The receipt verifier and this test must pass in every job/environment that runs them, with the strict receipt schema kept
  (extra field rejected, failed proof never masked), and must fail closed if the schema library is genuinely unavailable.
- Library-first: keep using zod (LIBRARY_ADMISSION in the PR body). Options to evaluate and record: make the dependency resolvable
  where the test runs, or ensure the job that runs the test has apps/api dependencies. A package.json/lockfile or .github change is
  owner-reserved scope: if the root fix needs one, stop with SCOPE_UPDATE_REQUIRED / the exact diff for the owner, do not work around it.
- Evidence: the exact test passing locally from a root-only install AND the GitHub api-chaos-worker + api-idempotency-protocol-chaos
  checks green on the PR head; also the stab-001a-storage lane log showing the receipt with cases_passed 8.
- README_IMPACT per the gate (likely NONE).
