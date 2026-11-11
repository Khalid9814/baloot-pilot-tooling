# PRIORITY TASK — Minimal fail-closed test-level split verifier for verify-move-identity (replaces #1692 and #1697)
TASK_CODE: MOVE-ID-SPLIT-1B
TASK_TITLE: Minimal fail-closed test-level split verifier for verify-move-identity
ISSUE_NUMBER: 1527
Decision: owner option 1 for #1681 (a test-level identity verifier) + owner limit «الحد من الان 5 جولات ثم تقسيم» (lesson 132); split-1692.md, split-1697.md.
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-move-id-split-1b
SOURCE MATERIAL (reuse what is sound): /home/khalid/work/baloot-autopilot3/baloot-state/split-1697/pr1697-full-15cdf64b.diff (sha256 4c8cf663045db2b77ba33f7495bccadf9e7999cb434fb643bd01c6c80a0f43ad) and every finding on #1692 and #1697 (gh pr view 1692/1697 --comments; baloot-state/evidence-1697.md,
  guidance-used-1692-*, guidance-used-1697-*). Bypasses found so far: aliased hooks, global describe, helper-registered hooks, hooks inside another test's
  arguments, relative imports resolving elsewhere, once-per-file hooks duplicated, a local function named beforeEach, default parameter initializers.
REQUIRED PROPERTY (fail closed, minimal allowlist, no name semantics):
  1. destination files live in the same directory as the source (keep); relativeDependenciesMatch still runs (keep);
  2. moved test calls: <testFn>(<string literal>, <function literal with NO parameters>[, <numeric literal>]); testFn must be a binding imported from 'vitest'
     (resolve the symbol with the TypeScript checker or by proving the identifier is an ImportSpecifier from 'vitest' with no shadowing declaration in scope);
  3. scaffolding that is DUPLICATED into a destination may contain ONLY: import declarations that bind names (no side-effect-only imports), type-only
     declarations (type/interface, `import type`), and describe(...) calls whose callee is the 'vitest' import binding (proven as in 2), whose title is a
     string literal and whose callback has ZERO parameters; nothing else — no hooks of any kind, no function/class/variable declarations, no expressions;
  4. any other duplicated statement, or anything unclassifiable -> logic change (fail closed). Splits needing hooks are reviewed manually (by design).
TESTS: one regression per bypass listed above (each must report logic > 0) + a positive control (imports + describe + literal tests) reporting logic 0.
  Put them in scripts/move-identity/test-level-split.test.mjs (NEW) imported from scripts/verify-move-identity-review.test.mjs (CI consumer).
EXPECTED_FILES: scripts/move-identity/classify.mjs (net-zero: 599 lines), scripts/move-identity/registrations.mjs, scripts/move-identity/test-level-splits.mjs (NEW),
  scripts/move-identity/test-level-split.test.mjs (NEW), scripts/verify-move-identity-review.test.mjs; new files <= 600 lines.
LIBRARY-FIRST: typescript compiler API (createSourceFile/forEachChild/TypeChecker or ImportSpecifier analysis); LIBRARY_ADMISSION per rules/library-docs.md.
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
SAFETY_CHECK: only EXPECTED_FILES; no existing move-identity test deleted or weakened; fail closed.
VERIFICATION: node --test scripts/move-identity/*.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: internal verifier behaviour.
MERGE POLICY: standing authorization via the merge gate. Risk HIGH (verifier that can falsely authorize a change): full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: refactor(move-identity): minimal fail-closed test-level split verification (MOVE-ID-SPLIT-1B)
PR: draft; title "refactor(MOVE-ID-SPLIT-1B): minimal fail-closed test-level split verification".
