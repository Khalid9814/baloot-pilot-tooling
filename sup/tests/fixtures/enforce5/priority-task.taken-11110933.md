# PRIORITY TASK — Move chaos, STAB-001A and governance lanes to the Ready caller (slice 3 of 3 of #1688) (owner 2026-11-09 «قسمه»)
GATE-MERGED: 1721
GATE-TASK-MERGED: ROOTFIX6-B2B
TASK_CODE: CI-READY-2-P1B3A
SPLIT (supervisor 2026-11-10, lesson 131 = max 2 lanes per slice; the B3 agent's NO_TASK was correct): this slice moves ONLY: chaos + governance lanes.
  .github files in scope: .github/workflows/ci-ready.yml (caller jobs for these lanes only), .github/workflows/api-idempotency-protocol-chaos-ci.yml, .github/workflows/baloot-governance-ci.yml; plus their pinning tests/plan entries.
  NOT here: STAB-001A (slice B3b), and NOT the ruleset context change (done by the owner at B3b's merge).
  STACK: ci-ready.yml shared with #1696 (registered, #1527 c6759053403).
NEXT_TASK: CI-READY-2-P1B3B
SCOPE ADJUSTMENT (agreed Claude–Codex, #1527 c6759384393): EXPECTED_FILES also: docs/ci/SELECTIVE_EXECUTION_CONTRACT.md (moved lanes' sections),
  scripts/ci-parity.sh (net-zero, or move the touched block into ONE new helper <= 600 lines), and the classifier job outputs in ci-ready.yml
  these lanes need (e.g. chaos/mobile). STACKS: overlaps with #1696 (ci-ready.yml) and #1701 (execution plan / stab-001a) are registered (c6759053403).
SCOPE ADJUSTMENT 2 (#1527 c6762873055): EXPECTED_FILES also includes scripts/verify-move-identity-review.test.mjs, ONLY its governance-workflow contract assertions (~line 288), following the moved lane exactly.
SCOPE ADJUSTMENT 3 (#1527 c6763070111, supersedes c6762873055 for this slice; that file stays in scope): EXPECTED_FILES also includes scripts/ci-parity-report-gates.qualification.test.mjs, scripts/ci-parity-report-gates.legal-consent-repair.test.mjs, scripts/ci-parity-report-gates.legal-consent.workflow.test.mjs, scripts/ci-parity-report-gates.workflow.test.mjs, scripts/ci/ci-4x-workflow.test.mjs, scripts/ci-parity-report-gates.lifecycle.test.mjs, scripts/ci-parity-report-gates.npm-cache.workflow.test.mjs, scripts/ci-parity-report-gates.process.test.mjs, scripts/ci/select-nightly-heavy-lanes.test.mjs, scripts/verify-api-runtime-chaos-regression.mjs, scripts/ci-cost-cache.test.mjs - ONLY assertions about the lanes this slice moves; follow each lane exactly, weaken nothing; a file whose hits do not concern a moved lane stays unchanged and is reported as checked-no-change.
TASK_TITLE: Move chaos, STAB-001A and governance lanes to the Ready caller (slice 3 of 3 of #1688)
WORK_BRANCH: codex/impl-ci-ready-2-p1b3a
EXPECTED_FILES: .github/workflows/ci-ready.yml (add these caller jobs only), .github/workflows/api-idempotency-protocol-chaos-ci.yml,
  .github/workflows/stab-001a-qualification-ci.yml, .github/workflows/baloot-governance-ci.yml,
  apps/api/src/game/runtime-recovery-007g-smoke-budget-config.spec.ts, and the existing contract tests/plan entries for these lanes
  (scripts/ci-execution-plan.json/.test.mjs, scripts/ci/ci-cost-timeouts.test.mjs, scripts/verify-draft-pr-workflows.test.mjs).
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «قسمه» (split #1688 into three slices B1 -> B2 -> B3; supervisor chat, recorded in baloot-state/split-1688.md)
BASE_BRANCH: main (fresh). Each slice starts only after the previous slice merged (GATE-TASK-MERGED).
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly): /home/khalid/work/baloot-autopilot3/baloot-state/split-1688/pr1688-full-d1372437.diff (sha256 f93cb1718bf08775a9e17f2de8d712badd3a944a0f870c3e1c32a6ec9645cfc9)
  plus every review finding #1688 received (gh pr view 1688 --comments; baloot-state/guidance-used-1688-*; evidence history). Especially:
  - the contract tests must assert the COMPLETE `if:` condition of each caller job and of each moved heavy job by exact string equality
    (not a fragment), with a negative test (`&& false` appended / ready_caller removed must fail);
  - put new assertions into EXISTING spec/test files where possible (a new apps/api *.spec.ts broke the typecheck:specs ratchet);
  - the Ready contracts job checks out with fetch-depth: 0 (ci-parity tests need the main ref);
  - required contexts keep their exact names; 007G canonical shape unchanged; STAB standalone trigger unchanged; fail closed.
SCOPE AGREEMENT (Claude supervisor + Codex NO_TASK 2026-11-09T17:38Z, within the owner-approved #1688 split objective): EXPECTED_FILES also includes scripts/ci/ci-4x-workflow.test.mjs (it pins the shapes of the moved workflows). Update only the assertions for the lanes this slice moves (chaos, STAB-001A, governance).
PINNING TESTS (lesson 116, found by git grep of the moved workflow names): before editing, run `git grep -l <workflow file name> -- scripts apps packages` for every workflow this slice moves; every listed test file is in EXPECTED_FILES for assertions about those lanes only.
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
OWNER-RESERVED: `.github` — the owner approves the exact final `.github` diff of THIS slice before merge (sup/approve-github.sh records it).
  Pre-review treats that approval as merge-gated, not as a pre-review blocker.
SIZE: at most ~400 changed lines of code+tests and at most 6 workflow files (pr-size.py, lessons 98/100). Do not exceed it; if you must, stop with NO_TASK and the reason.
VERIFICATION: node --test of every changed test file; vitest of every changed apps/api spec; npm --prefix apps/api run typecheck:specs; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff of this slice.
LOCAL GATE: heavy local gate in fix rounds (lessons 228/231/234: owner light-gate paths are Dependabot and after two local timeouts; the general exception waits for point (20a)); merge slot relies on GitHub CI (owner 2026-11-09).
README_IMPACT: NONE. README_IMPACT_REASON: CI orchestration only; no README-facing fact.
COMMIT MESSAGE: ci: move chaos, stab-001a and governance lanes to the ready caller (CI-READY-2-P1B3A)
PR: draft; title "ci(CI-READY-2-P1B3A): Move chaos, STAB-001A and governance lanes to the Ready caller (slice 3 of 3 of #1688)" (the "(CI-READY-2-P1B3A)" in the title is required: the next slice's gate looks for it).
