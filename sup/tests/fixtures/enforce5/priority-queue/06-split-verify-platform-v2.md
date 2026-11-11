# PRIORITY TASK — split scripts/verify-platform-v2-architecture.mjs (slice 1 of N) (SPLIT-VERIFY-PV2-1)
GATE-MERGED: 1710 
GATE-TASK-MERGED: MOVE-ID-SPLIT-1D
TASK_CODE: SPLIT-VERIFY-PV2-1
TASK_TITLE: split scripts/verify-platform-v2-architecture.mjs (slice 1 of N)
WORK_BRANCH: codex/split-verify-pv2-1
GOAL: scripts/verify-platform-v2-architecture.mjs is 9,925 lines (file-size budget 600). Move cohesive groups of functions into new
 modules under scripts/platform-v2-architecture/ (each <= 600 lines), as a PURE MOVE: behaviour identical, `npm run verify:move-identity -- origin/main HEAD` exits 0,
 the verifier's own command and tests give identical results before and after. This slice moves at most 2,000 lines (owner 2026-11-09 «خلها 2000 حد اقصى»); record the plan for the remaining slices
 in the PR body ("slice 1 of N") and lower the file's entry in scripts/file-size-budget.baseline.json with the repo command (`node scripts/verify-file-size-budget.mjs --write-baseline`).
EXPECTED_FILES: scripts/verify-platform-v2-architecture.mjs, new files under scripts/platform-v2-architecture/, scripts/file-size-budget.baseline.json.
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
COMMIT MESSAGE: refactor(SPLIT-VERIFY-PV2-1): split scripts/verify-platform-v2-architecture.mjs (slice 1 of N)
PR: draft; title "refactor(SPLIT-VERIFY-PV2-1): split scripts/verify-platform-v2-architecture.mjs (slice 1 of N)" (the "(SPLIT-VERIFY-PV2-1)" in the title is required).
