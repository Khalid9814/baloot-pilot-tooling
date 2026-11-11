# PRIORITY TASK — Ready workflow mechanism + S17a lane (slice 1 of 3 of #1688) (owner 2026-11-09 «قسمه»)
REQUEUED: 1
TASK_CODE: CI-READY-2-P1B1
TASK_TITLE: Ready workflow mechanism + S17a lane (slice 1 of 3 of #1688)
WORK_BRANCH: codex/impl-ci-ready-2-p1b1
EXPECTED_FILES: .github/workflows/ci-ready.yml (the Ready mechanism: classifier/contracts jobs, fetch-depth 0, and ONLY the S17a caller job),
  .github/workflows/s17a-waiting-room-release-postgres16-ci.yml, scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs,
  scripts/ci/docs-only-pr-classifier.test.mjs, scripts/ci/ci-4x-workflow.test.mjs, scripts/ci-parity-report-gates.workflow.test.mjs,
  scripts/verify-draft-pr-workflows.test.mjs, scripts/ci-parity.sh, docs/ci/SELECTIVE_EXECUTION_CONTRACT.md,
  apps/api/src/db/private-delivery-room-release.ci.spec.ts (existing file). Only the parts needed for the mechanism and S17a.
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
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
OWNER-RESERVED: `.github` — the owner approves the exact final `.github` diff of THIS slice before merge (sup/approve-github.sh records it).
  Pre-review treats that approval as merge-gated, not as a pre-review blocker.
SIZE: at most ~400 changed lines of code+tests and at most 6 workflow files (pr-size.py, lessons 98/100). Do not exceed it; if you must, stop with NO_TASK and the reason.
VERIFICATION: node --test of every changed test file; vitest of every changed apps/api spec; npm --prefix apps/api run typecheck:specs; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff of this slice.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI orchestration only; no README-facing fact.
COMMIT MESSAGE: ci: ready workflow mechanism + s17a lane (CI-READY-2-P1B1)
PR: draft; title "ci(CI-READY-2-P1B1): Ready workflow mechanism + S17a lane (slice 1 of 3 of #1688)" (the "(CI-READY-2-P1B1)" in the title is required: the next slice's gate looks for it).
NEXT_TASK: the next slice.
