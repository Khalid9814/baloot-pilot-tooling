# PRIORITY TASK — verify-move-identity recognises test-level spec splits (MOVE-ID-SPLIT-1)
TASK_CODE: MOVE-ID-SPLIT-1
TASK_TITLE: verify-move-identity recognises test-level spec splits
WORK_BRANCH: codex/move-id-split-1
GOAL: `npm run verify:move-identity` must report MOVED (not LOGIC) for a byte-identical test-level split: it()/test()/hook statements
 moved out of a describe() body in one spec file into a describe() with the SAME title in another spec file (the #1681 shape; #1681 got
 "0 moved, 0 glue, 5809 logic" for a correct split, see https://github.com/Khalid9814/baloot-platform/pull/1681#issuecomment-6744047685).
 Describe-title preservation, statement-multiset equality (nothing lost, added, duplicated or edited) and hook placement must be proven;
 any edit inside a moved statement stays LOGIC.
EXPECTED_FILES: scripts/move-identity/classify.mjs and the smallest set of scripts/move-identity/*.mjs modules the change needs, plus new
 tests in scripts/move-identity/ (a new test file is allowed) and its registration in the existing move-identity test list. Record the exact list in the PR body before the first edit.
TESTS (required): a correct it-level split -> exit 0 with MOVED counts; changed body, dropped test, duplicated test, renamed describe,
 moved hook to another describe -> each stays LOGIC (exit 1). Keep every existing move-identity test passing unchanged.
NOTE: also make apps/api/typecheck-specs-compiler.mjs's moved-block proof accept this result ONLY if it already consumes verify-move-identity output; otherwise leave it (separate task).
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 (supervisor chat): «ليش ما تبدأ بهذي كلها؟» approving the large-file plan, step 1 (move-identity understands test-level splits) then step 2 (split the large verify-*.mjs scripts); step 3 (server files) needs a separate owner-approved plan.
BASE_BRANCH: main (fresh).
SAFETY_CHECK: only EXPECTED_FILES; no runtime/rules/migration/package/workflow change; no test deleted or weakened; fail closed.
LIBRARY-FIRST: use the TypeScript compiler API already used by scripts/move-identity/syntax.mjs; no hand-written parser; record LIBRARY_ADMISSION in the PR body before coding.
SIZE: <= ~400 changed lines of logic per PR (pr-size.py); slice if larger ("slice k of N").
VERIFICATION: node --test of every changed/added test file; npm run test:verifier-targets (or its move-identity part); npm run verify:file-size-budget; git diff --check origin/main. Exit codes in the PR body.
MERGE POLICY: standing authorization via the merge gate.
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(MOVE-ID-SPLIT-1): verify-move-identity recognises test-level spec splits
PR: draft; title "refactor(MOVE-ID-SPLIT-1): verify-move-identity recognises test-level spec splits" (the "(MOVE-ID-SPLIT-1)" in the title is required).
