# PRIORITY TASK — Fix the red ci-cost-timeouts test on main: reusable-workflow caller jobs cannot carry timeout-minutes
ISSUE_NUMBER: 1527
TASK_CODE: FIX-MAIN-CI-COST-TIMEOUTS
TASK_TITLE: scripts/ci/ci-cost-timeouts.test.mjs must parse workflows with the installed YAML library and exempt reusable-workflow caller jobs (uses:), which GitHub does not allow to set timeout-minutes
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/fix-main-ci-cost-timeouts
EVIDENCE: on main 83c78982 `node --test scripts/ci/ci-cost-timeouts.test.mjs` fails: "ci-ready.yml:s17a must set timeout-minutes from 1 to 360". s17a in .github/workflows/ci-ready.yml is a reusable-workflow caller (`uses:`), introduced by the CI-READY-2 slices; GitHub Actions rejects timeout-minutes on such jobs, so the job cannot comply — the test's hand-written regex walker does not know job kinds. It surfaced in #1717's heavy local gate (affected node:test lane) and is part of main's failing test:verifier-targets baseline.
GOAL (root fix): replace the regex job walker with the installed YAML parser (LIBRARY_ADMISSION phase A first: record the package@version from npm ls, the exact API and docs receipt); for each job: if it has `uses:` (reusable caller) it is exempt from timeout-minutes but the CALLED workflow's jobs must each carry a bounded timeout (assert that for local `./.github/workflows/*.yml` callees); every other job must set timeout-minutes 1..360. Fail closed on unparseable workflow YAML.
EXPECTED_FILES: scripts/ci/ci-cost-timeouts.test.mjs; package.json (ONLY the test:verifier-targets script line, to add this test so a required CI lane runs it — the dry run found it orphaned, which is why main CI never caught the defect). No .github change, no dependency change.
SAFETY_CHECK: only EXPECTED_FILES; no assertion weakened for non-caller jobs; no .github or lockfile change; package.json changes only the test:verifier-targets script string.
VERIFICATION: node --test scripts/ci/ci-cost-timeouts.test.mjs (passes on main+fix); a negative test: a non-caller job without timeout still fails; a caller whose local callee job lacks a timeout fails; npm run lint; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: test-only fix.
MERGE POLICY: standing authorization via the merge gate; full review rules.
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
LOCAL GATE: heavy local gate in fix rounds (lessons 228/231/234).
COMMIT MESSAGE: fix(ci): parse workflows with the YAML library and exempt reusable callers from job timeouts (FIX-MAIN-CI-COST-TIMEOUTS)
PR: draft; title "fix(FIX-MAIN-CI-COST-TIMEOUTS): ci-cost-timeouts test vs reusable callers".
