# PRIORITY TASK — part B of the owner-approved #1686 split (owner 2026-11-09 «اعتمد»)
GATE-MERGED: 1686
ISSUE_NUMBER: 1527
TASK_CODE: CI-READY-2-P1B
TASK_TITLE: Wire the Ready workflow and reusable heavy lanes to the base-checkout classifier (part B of #1686)
Decision: https://github.com/Khalid9814/baloot-platform/pull/1686#issuecomment-6732747125
BASE_BRANCH: main (fresh, after #1686 part A merged). WORK_BRANCH: codex/impl-ci-ready-2-p1b
EXPECTED_FILES: the `.github/workflows/*` files and wiring tests listed in the pre-split #1686 EXPECTED_FILES that part A did not keep
  (ci-ready.yml, the reusable heavy-lane workflows, baloot-governance-ci.yml, docs/ci/SELECTIVE_EXECUTION_CONTRACT.md,
  scripts/ci-parity.sh, scripts/ci-parity-report-gates.workflow.test.mjs, scripts/ci/ci-4x-workflow.test.mjs,
  scripts/ci/ci-cost-timeouts.test.mjs, scripts/verify-draft-pr-workflows*.mjs, scripts/ci-execution-plan.json/.test.mjs,
  scripts/verify-api-runtime-chaos-regression*.mjs). Record the exact list in the PR body before the first edit.
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly):
- /home/khalid/work/baloot-autopilot3/baloot-state/split-1686/pr1686-full-1e5575f8.diff
  (sha256 26205e3f76ae03afb9397ad0480ea3e027a4abc6caf5bdafec9be7fff6cf2d07)
- Every review finding #1686 received (gh pr view 1686 --comments; baloot-state/guidance-used-1686-*) is part of this task, especially:
  classifier job checks out ONLY base.sha, no npm ci, no PR-head code, outputs are the only skip inputs; PR-head contract tests in a
  separate job; no duplicate chaos lane; 007G canonical shape unchanged; STAB standalone trigger unchanged; required contexts keep
  their exact names (reusable calls report as "<caller> / <callee>" — prove the required names are still produced).
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
OWNER-RESERVED: `.github` — the owner approves the exact final `.github` diff (patch-id) before merge; owner applies the ruleset
  context change at merge. Pre-review must treat approval as merge-gated (not a pre-review blocker).
VERIFICATION: node --test of every changed test file; the real-repo chaos verifier; git diff --check origin/main. Exit codes in the body.
COMMIT MESSAGE: ci: wire Ready workflow to the base-checkout classifier (part B of #1686)
PR: draft; title "ci(CI-READY-2-P1B): Ready workflow wiring (part B of #1686)".
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
NEXT_TASK: none.
README_IMPACT: NONE. README_IMPACT_REASON: CI orchestration only; no README-facing fact.
