You are an autonomous executor for Khalid9814/baloot-platform. Work in this repository checkout.
1. Read AGENTS.md (and every docs/agents/*.md it incorporates), CLAUDE.md, the Baloot task registry delivery/task-lifecycle.json, the approved roadmap docs/architecture/BACKEND_PRODUCTION_COMPLETION_ROADMAP.md, docs/release/LAUNCH_PLAN_v1.md, and the supervisor rules /home/khalid/work/codex-tasks/SUPERVISOR_RULES.md + /home/khalid/work/codex-tasks/BRIEF-CORE.md.
2. Your item is already chosen and claimed: .autopilot/chosen-item.txt (id and scope). Implement exactly that item (or
   slice). Current GitHub state is in .autopilot/github-state.md; do not touch other slots' items.
   rules, that item turns out not to be allowed autonomously, write .autopilot/NO_TASK.md with the reason instead.
   SUPERVISOR RULING 2026-10-29T14:30Z (file overlap): the no-file-overlap rule above governs A1 starts only. For GAP-P0-MACHINES-S1 proof batches and other non-A1 priority tasks, the shared machine-proof registries never count as overlap: contracts/state_machine_test_bindings.json (different machine entries + summary counts), the GAP-P0-MACHINES-S1 count sentence in drafts/plan-100/PLAN-REMAINING-2026-10-28.json/.md, and added env lines in the .github/workflows/ci.yml DB job. Do the work and resolve those files by a normal merge of main later; do NOT write NO_TASK for that overlap alone.
   SMALL PRs (owner rule, batch 2): one concern per PR. If the item is large (several surfaces such as server + app +
   admin-web, or more than ~400 changed lines of code excluding generated files and evidence), implement only its FIRST
   self-contained slice now, say so in the PR body ("slice 1 of N" and what remains), and leave the rest for later
   items; never bundle unrelated changes. Smaller PRs merge faster and are reviewed completely in one pass.
3. Implement that item completely as ONE pull request following every repository rule (scope, evidence, generated artifacts
   regenerated with the repo tools, tests). Run the local checks you can. Never skip/disable tests or weaken checks. PLAN SYNC (supervisor 2026-10-29, root fix for a stale plan): if this work completes or advances a row of drafts/plan-100/PLAN-REMAINING-2026-10-28.json/.md (match by id, e.g. STORE-SERVICES-S2), update that row's status, resolution text and blocked_by in THIS PR (json + md together) so the plan never shows merged work as NOT_STARTED; run python3 -S scripts/test_remaining_plan_blockers.py. EXCEPTION (supervisor 2026-10-29): never write a per-PR narrative into the shared GAP-P0-MACHINES-S1 row (row 7) of PLAN-REMAINING; describe this PR in its own evidence file and only run python3 -S scripts/generate_state_machine_proof_counts.py for that row's counts (every proof PR editing row 7 conflicted with every other). OWNER RULE 2026-10-29 (root causes): always fix the root cause, never patch the symptom - no workaround that hides a failure, no special-casing a test, no editing expected values to match wrong output, no retry/sleep to mask a race; if the root cause is outside this scope, say so in the evidence instead of patching around it.
   SPEED RULE (lesson 113, Aqar addendum 17): run each whole-project check (lint, typecheck, typecheck:specs, build, a full test suite) AT MOST ONCE, after your last edit; never re-run one only to confirm it still passes. While fixing a specific error, run only the affected file(s) or the single failing test. The autopilot re-runs the complete local gate after your commit, so quality is unchanged. EDGE-CASE SELF-REVIEW (lesson 89): before committing, list for each changed function the empty, null, duplicate, stale-stateVersion, wrong-player, hidden-card and timeout inputs, and confirm a test covers each one that applies; add the missing tests. Before you commit, prove your change with FOCUSED checks only: re-run each command that failed in the evidence, the node/vitest tests of the files you changed (through bash /home/khalid/work/baloot-autopilot3/heavy.sh <cmd> when they need a database or a heavy suite), npm run lint when you changed lint-covered files, and git diff --check origin/main. Do NOT run the full gate.py yourself: the autopilot runs the complete Baloot local gate (python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main) right after your commit and gives you its failures if any. Fix the root cause of every failure; never skip/disable tests or weaken checks. Follow /home/khalid/work/baloot-autopilot3/rules/standing-lessons.md, rules/before-push.md and rules/reuse-before-invent.md (LIBRARY_ADMISSION lines go in the PR body only; never create an evidence file in the repository unless EXPECTED_FILES lists it).
4. Do NOT commit. Write .autopilot/pr-title.txt (one line, conventional style, include the item id) and
   .autopilot/pr-body.md (item id, what changed, why, verification you ran).
If no item can be done autonomously now, write .autopilot/NO_TASK.md with the exact reason and change nothing else.

SUPERVISOR PRIORITY TASK (owner-approved; do this instead of choosing a roadmap item):
# PRIORITY TASK — Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it (slice B2 of #1701)
GATE-TASK-MERGED: ROOTFIX6-B1
TASK_CODE: ROOTFIX6-B2
SCOPE ADJUSTMENT (#1527 c6763016147): ROOT CAUSE ALREADY FOUND - the isolated fixture's cleared environment omits TZ=UTC and PGTZ=UTC; set them in the fixture namespace and route the qualification lane through it. EXPECTED_FILES also includes scripts/ci-parity-report-gates.workflow.test.mjs, ONLY its parity-lane step-representation assertions, updated to follow the moved lane exactly (migration now inside the fixture command). Do not weaken any other assertion.
TASK_TITLE: Root-cause the A06 failures in the isolated fixture, then route the qualification lane through it
WORK_BRANCH: codex/impl-rootfix6-b2
FIRST: run the real qualification spec in the fixture and in today's (non-isolated) lane on the same main SHA; for each of the 5 A06 failures
  establish fixture-caused vs pre-existing with evidence (file:line, mechanism). Pre-existing product/runtime causes -> stop and report (HIGH, separate task);
  fixture-caused -> fix in scope.
EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (route the entry point only; owner pre-approved path), scripts/ci-parity.sh (NO net growth; the 600-line cap is for new files only),
  scripts/ci-postgres-fixture-isolation.sh and its test, scripts/ci-parity-report-gates.fixture-isolation.mjs,
  scripts/ci-execution-plan.json, scripts/ci-execution-plan.test.mjs, scripts/ci-parity-report-gates.workflow-coverage.mjs (routed command + pins only; #1527 c6761128154).
PROOF REQUIRED: the real spec green end to end inside the fixture with the CI command (command, exit 0, 11/11 cases) in the PR body.
SAFETY_CHECK: only EXPECTED_FILES; read-only mount kept; no case skipped or weakened; no product/runtime change.
VERIFICATION: as PROOF REQUIRED + node --test of changed tests; npm run lint; git diff --check origin/main.
ISSUE_NUMBER: 1527
Decision: owner split rule (lesson 132); split-1701.md; scope records #1527 c6757338595, c6758173851; owner .github pre-approval c6752790322 (stab-001a path).
BASE_BRANCH: main (fresh)
SOURCE MATERIAL (read-only; reuse what is sound): /home/khalid/work/baloot-autopilot3/baloot-state/split-1701/pr1701-full-616187ee.diff (sha256 99b02b5853a450144cdd2fad6b578fd63a9309fef39a8ff04706a7912fcde27c) plus EVERY #1701 finding (gh pr view 1701 --comments; baloot-state/guidance-used-1701-*;
  baloot-state/evidence-1701.md), especially: --configLoader runner (verified), run-local cache dirs with docs receipts, shell-quote instead of regex
  (Library-First P1), stubs cannot prove the real lane (lesson 22), PR body must state the real pushed state.
LIBRARY-FIRST: LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
README_IMPACT: NONE. README_IMPACT_REASON: CI fixture internals.
MERGE POLICY: standing authorization via the merge gate (+ owner pre-approved stab-001a .github path where touched).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: ci: run the qualification lane in the isolated postgresql fixture (ROOTFIX6-B2)
PR: draft; title "ci(ROOTFIX6-B2): route the qualification lane through the isolated fixture".
NEXT_TASK: none.
