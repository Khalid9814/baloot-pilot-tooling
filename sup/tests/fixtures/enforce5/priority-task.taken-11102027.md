# PRIORITY TASK — Route the STAB-001A qualification lane through the isolated fixture (ROOTFIX6-B2B replacement after the #1715 split checkpoint)
TASK_CODE: ROOTFIX6-B2B
TASK_TITLE: STAB-001A qualification lane runs through the isolated PostgreSQL fixture
Decision: owner limit rule (lesson 132); split records baloot-state/split-1706.md and baloot-state/split-1715.md; scope records #1527 c6763016147, c6769325613 and c6773388166 (fixture git-metadata scope); .github pre-approval #1527 c6752790322 (stab-001a-qualification-ci.yml only). START from branch origin/codex/impl-rootfix6-b2b at 18267a5ecf2658ef125218274326181afa463c24 (git fetch origin codex/impl-rootfix6-b2b; the same diff is saved at /home/khalid/work/baloot-autopilot3/baloot-state/split-1715/pr1715-full-18267a5e.diff, sha256 7e630a8acc5b7ca4b79f74b35a415e008594a657f2802e6502ffa2747d1b03d0). Apply it to fresh main, then meet every property below in ONE round.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-rootfix6-b2b-r
EXPECTED_FILES:
- .github/workflows/stab-001a-qualification-ci.yml
- scripts/ci-execution-plan.json
- scripts/ci-execution-plan.test.mjs
- scripts/ci-parity-report-gates.fixture-isolation.mjs
- scripts/ci-parity-report-gates.workflow-coverage.mjs
- scripts/ci-parity-report-gates.workflow.test.mjs
- scripts/ci-parity-report-gates.lifecycle.test.mjs
- scripts/ci-parity.sh
- scripts/ci-postgres-fixture-isolation.sh
REQUIRED PROPERTIES:
(1) The qualification lane runs THROUGH the fixture (migration plus the exact qualification spec). A failure of either fails the lane.
(2) The lifecycle test "all runner lanes use a disposable worktree and leave the checkout byte-identical" still observes stab-001a-qualification RUN; it is never stubbed or skipped.
(3) No timeout is raised and no assertion is weakened. The pinned contract bundle passes twice in a row.
(4) The guard judges EFFECTIVE behaviour, not source text:
  - it injects a failing local verifier and rejects masking (`|| true`, `; true`, `set +e`, `|| :`, an exit code captured but not returned);
  - it judges the resolved configuration that both the workflow lane and the local lane actually use;
  - it rejects an exported `{}` with dead matched expressions, a local generated config of `{}`, a config rooted at the wrong API path, `--passWithNoTests`, a disabled verifier, a masked Vitest failure, and a duplicate report argument or duplicate local expected SHA.
(5) NEW (the #1715 round-5 regression): the guard and its contract tests must pass in the Ready workflow's environment, where the contract test runs after the ROOT `npm ci` and BEFORE apps/api dependencies are installed (ci-ready.yml line ~78). The guard must not need apps/api/node_modules. Resolve the configuration with root-installed tooling, or evaluate the config file without importing API-only packages. ci-ready.yml is NOT in scope and must not change. Prove it by running the focused contract test in a clean checkout with root dependencies only, and record the command and exit 0 in the PR body.
MANDATORY TESTS: one regression test per probe in (4); a test that runs the contract bundle with apps/api/node_modules absent; the stub argv probes and failure injection carried over from #1706 and #1715.
ATTACK: before finishing, try at least 3 new bypasses of your own and fix any that pass. Put a table in the PR body: probe | command | REJECTED/ACCEPTED.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit.
C21b: the pilot runs the independent Luna pre-review at pre-review time (lesson 199). Do not run codex yourself.
SAFETY_CHECK: only EXPECTED_FILES; the .github change is limited to the approved stab-001a-qualification-ci.yml; scripts/ci-parity-report-gates.lifecycle.test.mjs also fails on base (pinned) and is not this task's defect, unless this change affects it.
VERIFICATION: node --test on every EXPECTED test file; npm run test:verifier-targets; the clean-checkout root-deps-only contract run in (5); the qualification lane locally through the fixture; npm run lint; git diff --check origin/main.
LOCAL GATE: the owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
COMMIT MESSAGE: ci(stab-001a): run qualification through the isolated PostgreSQL fixture (ROOTFIX6-B2B)
PR: draft; title "ci(ROOTFIX6-B2B): run qualification in isolated PostgreSQL fixture". Body: "Replacement for #1715 (split checkpoint, baloot-state/split-1715.md); slice 2 of the #1706 split".
MERGE POLICY: standing authorization via the merge gate; .github approval via the pre-approval row (exact-diff pin to be recorded for the new head).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: CI harness only.
