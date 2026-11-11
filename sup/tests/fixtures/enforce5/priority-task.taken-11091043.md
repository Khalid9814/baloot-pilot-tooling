# PRIORITY TASK — speed up the slowest local test lane (owner 2026-11-09 «اعتمد ال5 كلها ونقيس الاثر», item 5)
ISSUE_NUMBER: 1527
TASK_CODE: PERF-SEC04-TEST-SPEED
TASK_TITLE: Find and remove avoidable waiting in the sec04 private-delivery boundary test lane (883 s locally)
BASE_BRANCH: main. WORK_BRANCH: codex/perf-sec04-test-speed
GOAL (required property, not a method): the lane `node --test scripts/verify-sec04-private-delivery-boundary.test.mjs` (and whatever heavy.sh lane runs
  the sec04 private-delivery suite) finishes materially faster with IDENTICAL coverage and assertions. First MEASURE: record per-test
  durations (node --test reporter) and identify where time goes (fixed sleeps/timeouts, serial setup that could be shared, repeated
  builds, polling intervals). Fix only causes that are waits or duplicated work; never weaken, skip, or shorten a protection check.
EXPECTED_FILES: decided after measurement and recorded in the PR body BEFORE the first edit (only the sec04 test/fixture files and
  their direct helpers; no runtime/product code, no .github, no package or lockfile changes). If the real fix needs other paths, stop
  with SCOPE_UPDATE_REQUIRED.
SAFETY_CHECK: only EXPECTED_FILES; no test deleted/skipped/weakened (removed-tests.py clean); hidden-information / private-delivery
  assertions unchanged in meaning; git diff --check clean.
VERIFICATION: before/after timing of the lane (same machine, record both), the lane's tests pass, removed-tests.py, git diff --check.
COMMIT MESSAGE: test(sec04): remove avoidable waits in the u-aggregation lane
PR: draft; title "test(sec04): speed up the u-aggregation lane (PERF-SEC04-TEST-SPEED)"; body = measurement table before/after,
  causes found, EXPECTED_FILES, verification with exit codes, LIBRARY_ADMISSION if any, README_IMPACT: NONE + reason, README_FRESHNESS_STATE.
MERGE POLICY: standing authorization via the merge gate.
README_IMPACT: NONE. README_IMPACT_REASON: test-lane internals only.
