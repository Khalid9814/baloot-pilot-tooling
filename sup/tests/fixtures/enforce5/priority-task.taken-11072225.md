# PRIORITY TASK (owner decision 2026-11-07 ~22:20Z: «أ) نسوي A2 (الإيصالات) أول، وبعدها #1675»)
ISSUE_NUMBER: 1527 (record the PR on it)
TASK_CODE: B029-1A2
TASK_TITLE: STAB storage proof receipts for the rules publication lane (A2 of the #1558 split)
BASE_BRANCH: main (contains A1 = #1558 merged 77f9c6b3)
WORK_BRANCH: codex/b029-1a2-stab-storage-receipts
OPEN A NEW DRAFT PR. Body must link #1558, the split decision https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6681616278, and this owner decision.

## What A2 restores (source of truth: commit 67300756, the pre-split #1558 head; `git show 67300756:<path>`)
- scripts/ci-parity-stab-storage.sh — the shared proof script that writes the receipt (stab-storage-proof-receipt-v1: cases_passed, exit_code, format, proof_script_sha256, run_nonce).
- .github/workflows/stab-001a-real-postgres-ci.yml — REPLACE the A1 plain step "Run rules publication real PG18 contract" with the owner-approved receipt step "Prove rules publication persistence on disposable PG18" exactly as in 67300756 (nonce + script sha256 + receipt verification, cases_passed must be 8). No other workflow change. This is an owner-reserved path: the merge waits for the owner's approval of the exact diff (the supervisor asks him).
- scripts/ci-parity.sh — the local mirror runs the same proof script and receipt check instead of the plain vitest step.
- scripts/ci-execution-plan.json + scripts/ci-execution-plan.test.mjs — re-pin the workflow source hash and lane commands (one statement per line; the test file is at 600 lines: do not grow it — table-drive or extract a cohesive helper if needed).
- scripts/ci-parity-report-gates.workflow.test.mjs — the receipt-step expectations from 67300756, adapted to current main.
- scripts/verify-stab-001a-dormant.mjs/.test.mjs only if the proof script needs the same bounded exception as the spec (TypeScript-checker based, as merged in A1).

## Rules
- The spec stays `url ? describe : describe.skip` (repo convention); the receipt step makes the lane fail closed when the 8 cases do not run.
- Light local checks only (owner exception #1527 c6699296350 applies to the #1558 split); GitHub CI judges heavy lanes; cite the stab-001a-storage(-heavy) log line showing the receipt with cases_passed 8.
- LIBRARY_ADMISSION in the PR body for any generic logic; never hand-write a parser.
- README_IMPACT: NONE (CI evidence only) unless the diff proves otherwise.
- After A2 merges, #1675 (B029-1B, depends on ci-parity-stab-storage.sh and the receipt step) is resumed by the supervisor.

## Supervisor note 2026-11-07T22:24:38Z
The first attempt stopped on the overlap check (#1682 also touches scripts/ci-parity.sh, disjoint hunk). Coordination recorded: https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6713823266 and registered in devtools/overlap-stacks.json. Always run overlapcheck with --self-task B029-1A2 (verified: RESULT CLEAR). Proceed with the implementation.
