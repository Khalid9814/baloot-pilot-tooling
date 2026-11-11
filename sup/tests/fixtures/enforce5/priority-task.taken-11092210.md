# PRIORITY TASK — Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)
REQUEUED: 1
TASK_CODE: ROOTFIX6-A
TASK_TITLE: Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)
WORK_BRANCH: codex/impl-rootfix6-a
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh (NEW), scripts/ci-postgres-fixture-isolation.test.mjs (NEW). Nothing else:
  no workflow, no ci-parity, no execution plan, no README (slice B wires it). Each file at most 600 lines.
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «نكمل جولة 1665 بعدها اذا ماضبط يقسم» and «الحد من الان 5 جولات ثم تقسيم» (lesson 132); record baloot-state/split-1665.md
BASE_BRANCH: main (fresh).
SOURCE MATERIAL (read-only; re-derive against current main, do not copy blindly): /home/khalid/work/baloot-autopilot3/baloot-state/split-1665/pr1665-full-653f2767.diff (sha256 ccad2e65b8aaea933ff211f6e8905819d40c0d032d352f3543e8b536c39594e5)
  plus EVERY review finding #1665 received (gh pr view 1665 --comments; baloot-state/guidance-used-1665-*; baloot-state/evidence-1665.md).
  The latest: `npm run verify:file-size-budget` failed with FILE_SIZE_NEW_OVER_BUDGET scripts/ci-parity-report-gates.workflow-coverage.mjs 602 > 600.
LIBRARY-FIRST: record LIBRARY_ADMISSION before the first edit; parse YAML/JSON with the installed libraries, never regex.
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package change; no test deleted or weakened; fail-closed everywhere.
VERIFICATION: node --test of every changed test file; npm run verify:file-size-budget; npm run lint; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate (+ owner .github approval where .github changes).
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: new unwired script and its tests; README changes ship with the wiring in slice B.
COMMIT MESSAGE: ci: add isolated disposable postgresql fixture script (ROOTFIX6-A)
PR: draft; title "ci(ROOTFIX6-A): Isolated disposable PostgreSQL cluster script and tests (slice A of #1665)".
NEXT_TASK: ROOTFIX6-B.
