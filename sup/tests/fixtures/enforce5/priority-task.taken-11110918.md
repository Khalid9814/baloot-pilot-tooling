# PRIORITY TASK — Root-fix the CI hang of the ci-parity lifecycle test (recurring CI defect, lesson 212)
REQUEUED: 2
GATE-MERGED: 1717
FALLBACK (plan v49 cifix_fallback): if #1717 hits the lifecycle hang in CI (one controlled rerun allowed), the supervisor may lift this gate under a recorded Claude–Codex agreement; then serialize with #1717 on scripts/ci-parity.sh by rebase.
ISSUE_NUMBER: 1527
TASK_CODE: CIFIX-LIFECYCLE-1
TASK_TITLE: Remove the root cause of the runner hang in scripts/ci-parity-report-gates.lifecycle.test.mjs on the CI runner
OWNER: chat approval «نعم افتح», recorded in codex-tasks/claude-ledger.md (2026-11-10, CIFIX-LIFECYCLE-1).
BASE_BRANCH: main. WORK_BRANCH: codex/cifix-lifecycle-1
EVIDENCE: governance-validators :: Verifier target checker tests failed with the same signature on #1686 (628e7167), #1694 (6f1a7d02), #1706 (883d6a99) and #1714 (1af17dd6, run 42919446341 job 130190293706). In the failing run the stubbed lanes each finish in ~1s (exit 86), then the runner prints "=== runtime-recovery-007g-smoke === ... Using the run-owned disposable PostgreSQL cluster on 127.0.0.1." and never finishes that lane before the helper's 30 s bound, so the assertion /SKIPPED mobile-rc-android:/ (lifecycle.test.mjs:92) fails. It passes locally (8/8) and usually on CI, so the cause is a CI-runner-only wait (e.g. a blocking call, unclosed handle, or cluster/port wait inside the 007g-smoke lane path when stubbed) - find it.
GOAL: identify and remove the root cause so the lifecycle test is deterministic on the self-hosted CI runner. FORBIDDEN as the fix: raising the 30 s bound, retries, skipping or weakening any assertion (all-lanes, worktree-integrity, hosted-only), or excluding the 007g lane.
EXPECTED_FILES: scripts/ci-parity-report-gates.lifecycle.test.mjs, scripts/ci-parity-report-gates.runner-support.mjs, and the ci-parity runner/lane script that contains the root cause (scripts/ci-parity*.sh or scripts/ci-parity*.mjs). Record the exact list in the PR body before editing; .github is out of scope.
SAFETY_CHECK: wait for #1717 (shared scripts/ci-parity.sh) to merge, then rebase on main; only EXPECTED_FILES; no test weakened; no timeout raised; no runtime/app code; no .github.
VERIFICATION: reproduce first the CI way (CI=true, PATH without local PostgreSQL/Flutter, CPU-throttled e.g. taskset -c 0 / nice) and show the hang; then show node --test scripts/ci-parity-report-gates.lifecycle.test.mjs passes 20 consecutive times under the same conditions; npm run test:verifier-targets; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: CI test-harness reliability fix only.
MERGE POLICY: standard merge gate (independent exact-head review, CI green, Claude–Codex agreement).
