# PRIORITY TASK — Move sec04 u-aggregation real-PostgreSQL lanes to the Ready caller (slice B2c of #1691) (owner 2026-11-09 «نقسم»)
GATE-TASK-MERGED: CI-READY-2-P1B2B
TASK_CODE: CI-READY-2-P1B2C
TASK_TITLE: Move sec04 u-aggregation real-PostgreSQL lanes to the Ready caller (slice B2c of #1691)
WORK_BRANCH: codex/impl-ci-ready-2-p1b2c
EXPECTED_FILES: .github/workflows/ci-ready.yml (add ONLY the classifier outputs, caller jobs and required-context jobs for these lanes), .github/workflows/sec04-private-delivery-u-aggregation-ci.yml, apps/api/src/db/private-delivery-room-release.ci.spec.ts (only if it pins this lane),
  and the pinning tests found by git grep for these workflows (assertions for these lanes only; typically scripts/ci/ci-4x-workflow.test.mjs,
  scripts/ci/ci-cost-timeouts.test.mjs, scripts/ci/docs-only-pr-classifier.test.mjs, scripts/verify-draft-pr-workflows.test.mjs,
  scripts/status-ledger-fixtures/*.test.mjs when they pin these lanes).
PLACEMENT (packet dry run): apps/api/src/db/private-delivery-room-release.ci.spec.ts mutates the FIRST `ready_caller: true` in ci-ready.yml
  (S17a negative test). Place new caller jobs AFTER the s17a job; if that is impossible, that spec's mutation target is in EXPECTED_FILES for this fix only.
STACK: registered overlap stack with #1696 (SEC-SCANS-FIX-1) on ci-ready.yml (#1527 c6756582991, same pattern as B2b): overlapcheck treats it as self.
LANES: sec04-private-delivery-u-aggregation (caller job needs permissions checks: read + contents: read)
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «نقسم» (split #1691 = slice B2 of #1688 into B2a -> B2b -> B2c; supervisor chat, recorded in baloot-state/split-1691.md)
BASE_BRANCH: main (fresh). Each slice starts only after the previous slice merged (GATE-TASK-MERGED).
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly): /home/khalid/work/baloot-autopilot3/baloot-state/split-1691/pr1691-full-fba5c9f3.diff (sha256 dc697fb22c791be791ea171bae8d93833a6f69bb8b1c8de237af2b3f1b0d569c)
  plus every review finding #1691 received (gh pr view 1691 --comments; baloot-state/guidance-used-1691-*; baloot-state/evidence-1691.md). Especially:
  - LIBRARY-FIRST (Codex P1 on #1691): contract tests parse workflows with the repository's YAML parser helper (`parseRepositoryWorkflowYaml` / the installed `yaml` package),
    never regex or hand-written scanning; record LIBRARY_ADMISSION before the first edit;
  - the contract tests assert the COMPLETE `if:` condition of each caller job, each required-context job and each moved heavy job by exact string equality,
    with negative tests (`&& false` appended / ready_caller removed / classifier failure must fail closed);
  - scripts/ci/docs-only-pr-classifier.test.mjs must pass on the head (it failed the Ready contracts job on #1691 da87ef3c);
  - put new assertions into EXISTING test files; no new apps/api *.spec.ts;
  - required context names stay exactly the same; docs-only message exactly `docs-only: skipped heavy lane by owner rule #721 c6447681111`; 007G canonical shape unchanged; fail closed.
PINNING TESTS (lesson 116): before editing, run `git grep -l <workflow file name> -- scripts apps packages` for every workflow this slice moves; every listed test file
  that asserts the moved trigger/conditions is in EXPECTED_FILES for assertions about THOSE lanes only. Do not touch other lanes' assertions.
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
OWNER-RESERVED: `.github` — the owner approves the exact final `.github` diff of THIS slice before merge (sup/approve-github.sh records it).
  Pre-review treats that approval as merge-gated, not as a pre-review blocker.
SIZE: at most ~400 changed lines of code+tests and at most 6 workflow files (pr-size.py). If you must exceed it, stop with NO_TASK and the reason.
VERIFICATION: node --test of every changed test file; the full Ready contracts command from ci-ready.yml; vitest of every changed apps/api spec;
  npm --prefix apps/api run typecheck:specs; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff of this slice.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI orchestration only; no README-facing fact.
COMMIT MESSAGE: ci: move sec04 u-aggregation lanes to the ready caller (CI-READY-2-P1B2C)
PR: draft; title "ci(CI-READY-2-P1B2C): Move sec04 u-aggregation real-PostgreSQL lanes to the Ready caller (slice B2c of #1691)" (the "(CI-READY-2-P1B2C)" in the title is required: the next slice's gate looks for it).
NEXT_TASK: CI-READY-2-P1B3.
