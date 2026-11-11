# PRIORITY TASK — split scripts/verify-mobile-game-state-seat-mapping.mjs (slice 1 of N) (SPLIT-VERIFY-SEATMAP-1)
GATE-MERGED: 1710 
GATE-TASK-MERGED: SPLIT-VERIFY-PV2-1
TASK_CODE: SPLIT-VERIFY-SEATMAP-1
TASK_TITLE: split scripts/verify-mobile-game-state-seat-mapping.mjs (slice 1 of N)
WORK_BRANCH: codex/split-verify-seatmap-1
GOAL: scripts/verify-mobile-game-state-seat-mapping.mjs is 6,318 lines. Same method as SPLIT-VERIFY-PV2-1: pure move into
 scripts/mobile-game-state-seat-mapping/ modules (<= 600 lines each), verify:move-identity exits 0, identical verifier results, at most 2,000 lines (owner 2026-11-09 «خلها 2000 حد اقصى») moved,
 "slice 1 of N" plan in the PR body, baseline entry lowered with the repo command.
EXPECTED_FILES: scripts/verify-mobile-game-state-seat-mapping.mjs, new files under scripts/mobile-game-state-seat-mapping/, scripts/file-size-budget.baseline.json.
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 (supervisor chat): «ليش ما تبدأ بهذي كلها؟» approving the large-file plan, step 1 (move-identity understands test-level splits) then step 2 (split the large verify-*.mjs scripts); step 3 (server files) needs a separate owner-approved plan.
BASE_BRANCH: main (fresh).
VERIFIER-SCOPE: refactor-only (behaviour-preserving; no classification or acceptance logic added or changed)
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package/workflow change; no test deleted or weakened; fail closed.
LIBRARY-FIRST: use the TypeScript compiler API already used by scripts/move-identity/syntax.mjs; no hand-written parser; record LIBRARY_ADMISSION in the PR body before coding.
SIZE: <= ~400 changed lines of logic per PR (pr-size.py); slice if larger ("slice k of N").
VERIFICATION: node --test of every changed/added test file; npm run test:verifier-targets (or its move-identity part); npm run verify:file-size-budget; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate.
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(SPLIT-VERIFY-SEATMAP-1): split scripts/verify-mobile-game-state-seat-mapping.mjs (slice 1 of N)
PR: draft; title "refactor(SPLIT-VERIFY-SEATMAP-1): split scripts/verify-mobile-game-state-seat-mapping.mjs (slice 1 of N)" (the "(SPLIT-VERIFY-SEATMAP-1)" in the title is required).
