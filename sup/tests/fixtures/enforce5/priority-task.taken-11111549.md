# PRIORITY TASK — Move the chaos lane to the Ready caller (split of #1724, slice A1 of 2)

GATE-TASK-MERGED: CI-READY-2-P1B2C
TASK_CODE: CI-READY-2-P1B3-CHAOS
TASK_TITLE: Move the api-idempotency-protocol-chaos lane to the Ready caller (split of #1724, slice A1)
ISSUE_NUMBER: 1527
DECISION:
- Owner 2026-11-09 «قسمه»: the #1688 split.
- Owner rule lesson 132: split at 5 fix rounds.
- Supervisor split record: baloot-state/split-1724.md.

BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-ci-ready-2-p1b3-chaos
NEXT_TASK: CI-READY-2-P1B3A (the governance slice A2)

**Scope.** This slice moves ONLY the chaos lane, api-idempotency-protocol-chaos-ci.yml.
- Do NOT touch .github/workflows/baloot-governance-ci.yml.
- Do NOT add governance caller jobs.
- Do NOT add or rename required contexts.

**EXPECTED_FILES:**
- .github/workflows/ci-ready.yml (classifier outputs `chaos` and `mobile`, and the `chaos` caller job only)
- .github/workflows/api-idempotency-protocol-chaos-ci.yml
- the chaos-lane assertions only in:
  - scripts/ci-parity-report-gates.workflow.test.mjs
  - scripts/ci/ci-4x-workflow.test.mjs
  - scripts/verify-draft-pr-workflows.test.mjs
- docs/ci/SELECTIVE_EXECUTION_CONTRACT.md (chaos section only)
- apps/api/src/game/runtime-recovery-007g-smoke-budget-config.spec.ts, only if the chaos move needs it, as it did in #1724

**SOURCE MATERIAL** (read-only; re-derive against current main and do not copy blindly):
- baloot-state/split-1724/pr1724-full-7f2e1f49.diff, sha256 150475224daf732c3d7b38f8a72f7f9c7db0536a1cf1d3ede0915b7b32a467c2. Take the chaos parts.
- Every review finding on #1724 and #1688 about the chaos lane: `gh pr view 1724 --comments`, baloot-state/guidance-used-1724-*, and baloot-state/review-batch-1724-*.combined.

**REQUIRED PROPERTIES:**
- The contract tests assert the COMPLETE `if:` condition of the chaos caller job and of each moved heavy job by exact string equality, with a negative test: appending `&& false` or removing ready_caller must fail.
- Classifier fallbacks fail closed: a failed or skipped classifier counts as 'affected'.
- Every permission requested by api-idempotency-protocol-chaos-ci.yml is granted by its caller job. A test parses both files and fails otherwise.
- The 007G canonical shape is unchanged. Required context names are unchanged.
- api-idempotency-protocol-chaos-ci.yml keeps the literal path entry `.github/workflows/runtime-recovery-007g-multi-instance-smoke-ci.yml` that scripts/verify-api-runtime-chaos-regression.mjs (section 7) requires, as #1724 did. Do NOT edit that verifier or its test; they stay out of scope (dry-run gap resolved by keeping the reference).

**PINNING TESTS** (lesson 116): run `git grep -l api-idempotency-protocol-chaos-ci -- scripts apps packages` first. Every listed file is in scope, for chaos assertions only.

**SAFETY_CHECK:** only EXPECTED_FILES; no runtime, rules, migration or package change; no test deleted or weakened; fail-closed.

**OWNER-RESERVED:** `.github`. The owner approves the exact final `.github` diff before merge (sup/approve-github.sh). This approval is merge-gated, not a pre-review blocker.

**SIZE:** at most about 250 changed lines and 2 workflow files.

**VERIFICATION:**
- node --test of every changed test file;
- vitest of any changed apps/api spec;
- `npm --prefix apps/api run typecheck:specs`;
- `git diff --check origin/main`.

Put the exit codes in the PR body.

**MERGE POLICY:** the merge gate, plus the owner's approval of the exact `.github` diff.

**LOCAL GATE:** the owner's CI-cost exception (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.

**README_IMPACT:** NONE. README_IMPACT_REASON: CI orchestration only.

**COMMIT MESSAGE:** `ci: move the chaos lane to the ready caller (CI-READY-2-P1B3-CHAOS)`

**PR:** draft, titled "ci(CI-READY-2-P1B3-CHAOS): Move the chaos lane to the Ready caller (split of #1724, slice A1)".
