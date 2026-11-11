# PRIORITY TASK — Wire the mobile locale/RTL verifier tests into a CI lane (follow-up of #1659 ACCEPTED_NONBLOCKING_P2)
GATE-TASK-MERGED: CI-READY-2-P1B3B
GATE-MERGED: 1659
ISSUE_NUMBER: 1527
TASK_CODE: CI-MOBILE-RTL-CONSUMER
TASK_TITLE: CI consumer for scripts/mobile-locale-store-ast.test.mjs and scripts/verify-mobile-arabic-rtl-product.test.mjs
BASE_BRANCH: main. WORK_BRANCH: codex/ci-mobile-rtl-consumer
EXPECTED_FILES: the CI plan/parity files that register node test lanes (scripts/ci-execution-plan.json/.test.mjs, scripts/ci-parity.sh, and the workflow job that runs those lanes). Record the exact list in the PR body before editing.
OWNER-RESERVED: .github - the owner approves the exact .github diff before merge.
SAFETY_CHECK: only EXPECTED_FILES; no test weakened.
VERIFICATION: node --test of the two tests and of every changed plan test; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: CI wiring only.
