
---
BEFORE PUSH (Baloot):
1. `git diff --check origin/main` exits 0; changed files are exactly the task's EXPECTED_FILES (plus any recorded scope decision).
2. The full local gate passes: `python3 /home/khalid/work/codex-tasks/devtools/gate.py <worktree> --base origin/main` (a failure that is identical on origin/main is pre-existing: record the base-run proof).
3. overlapcheck: `/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task <TASK_CODE> [--self-pr <PR>] <paths>` exits 0.
4. A workflow file changed (owner-approved bytes only): if that workflow is ALREADY registered in scripts/ci-execution-plan.json (a suite's "workflow") or in the coverage list of scripts/ci-parity-report-gates.workflow.test.mjs, update its pins / ci-parity.sh mirror in the same PR. Do NOT add new suites or coverage entries for unregistered workflows (the plan schema allows a fixed suite set; lesson 68). Always run node --test scripts/ci-execution-plan.test.mjs scripts/ci-parity-report-gates.workflow.test.mjs.
5. New tests: name the CI job + command that runs each one; npm run verify:file-size-budget passes.
6. The PR body states the task packet, LIBRARY_ADMISSION lines, a "Pre-push self-attack" section, README_IMPACT / README_IMPACT_REASON / README_FRESHNESS_STATE, and the owner decisions it relies on.
7. Push normally (never force), then verify LOCAL = REMOTE = PR head.
