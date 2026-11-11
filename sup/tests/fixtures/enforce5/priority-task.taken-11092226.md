# PRIORITY TASK — Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)
REQUEUED: 2
TASK_CODE: ROOTFIX6-A
TASK_TITLE: Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)
WORK_BRANCH: codex/impl-rootfix6-a
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh (NEW), scripts/ci-postgres-fixture-isolation.test.mjs (NEW),
  .github/workflows/stab-001a-qualification-ci.yml (ONLY the owner-approved #1665 step = the CI consumer of the new test required by
  Standing Lesson 23: `Install and verify fixture sandbox prerequisites, then test` — apt-get install bubblewrap, the line
  `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, verify `bwrap --version` = bubblewrap 0.9.0, bwrap smoke run,
  `node --test scripts/ci-postgres-fixture-isolation.test.mjs`; byte-identical to #1665's approved hunk, sha256 84dbd93b…),
  plus any existing test that pins the stab-001a workflow's steps (git grep stab-001a-qualification-ci -- scripts apps), for that step only;
  scripts/ci-parity-report-gates.workflow-coverage.mjs only if it must list the step, and it must stay <= 600 lines.
  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs and scripts/ci-parity.sh (the stab-001a workflow is registered
  there and mirrored in ci-parity.sh; repository rules require them to change with it — for this step only).
  NOT here (slice B): routing the qualification entry point through the script, README.
CORRECTION 2 (supervisor 22:30Z): second SCOPE_UPDATE_REQUIRED (execution plan + ci-parity mirror) accepted; the paths above are the agreed adjustment.
Each file at most 600 lines.
CORRECTION (supervisor, 2026-11-09 22:15Z): the first packet for this slice omitted the CI consumer and ended SCOPE_UPDATE_REQUIRED.
  This packet is the agreed scope adjustment within the owner-approved #1665 split objective.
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
README_IMPACT: NONE. README_IMPACT_REASON: the script is only exercised by its own CI test step; README changes ship with the wiring in slice B.
COMMIT MESSAGE: ci: add isolated disposable postgresql fixture script and its ci test step (ROOTFIX6-A)
PR: draft; title "ci(ROOTFIX6-A): Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)".
NEXT_TASK: ROOTFIX6-B.
