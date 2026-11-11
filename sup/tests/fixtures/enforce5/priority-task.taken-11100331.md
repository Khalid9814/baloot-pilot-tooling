# PRIORITY TASK — Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)
GATE-TASK-MERGED: ROOTFIX6-A
TASK_CODE: ROOTFIX6-B
TASK_TITLE: Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)
WORK_BRANCH: codex/impl-rootfix6-b
EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (ONLY to route the qualification entry point through the script; the
  bubblewrap/sysctl test step already shipped in ROOTFIX6-A), scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs (only if the routing needs them; the step registration shipped in A), scripts/ci-parity-report-gates.workflow-coverage.mjs
  (must stay <= 600 lines: move code into an existing helper or trim, do not grow it), scripts/ci-parity-report-gates.workflow.test.mjs, scripts/ci-parity.sh, README.md.
SCOPE ADJUSTMENT (agreed Claude–Codex, #1527 c6757338595): EXPECTED_FILES also includes scripts/ci-postgres-fixture-isolation.sh and
  scripts/ci-postgres-fixture-isolation.test.mjs, ONLY for: a loopback TCP listener, a dedicated per-run database, applying the Prisma migrations
  into it, and tests for each (incl. fail-closed cases). Each file <= 600 lines; isolation/disposal unchanged; no test weakened.
SCOPE ADJUSTMENT 2 (agreed Claude–Codex, #1527 c6758173851): EXPECTED_FILES also includes scripts/ci-parity-report-gates.fixture-isolation.mjs,
  ONLY to stage the fixture wrapper into the temporary checkout + the matching assertion; <= 600 lines; no check weakened.
ALSO: follow-up thread PRRT_kwDOSYPzxs60Zu-s — the qualification entry point runs through scripts/ci-postgres-fixture-isolation.sh.
OWNER-RESERVED: `.github` — the owner PRE-APPROVED this slice's stab-001a-qualification-ci.yml diff (#1527 c6752790322; recorded per head by the pilot, lesson 133). Any other .github path needs a new owner approval.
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
README_IMPACT: UPDATE_REQUIRED. README_IMPACT_REASON: the qualification lane's PostgreSQL fixture changes (as #1665's README lines).
COMMIT MESSAGE: ci: run the qualification lane through the isolated postgresql fixture (ROOTFIX6-B)
PR: draft; title "ci(ROOTFIX6-B): Wire the qualification lane through the isolated PostgreSQL fixture (slice B of #1665)".
NEXT_TASK: none.
