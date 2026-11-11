# PRIORITY TASK — Closed node-kind allowlist for the test-level split verifier (replaces #1705, #1697, #1692)
TASK_CODE: MOVE-ID-SPLIT-1C
TASK_TITLE: Test-level split verification with a closed node-kind allowlist
Decision: owner limit «الحد من الان 5 جولات ثم تقسيم» (lesson 132); owner «ادمج الصارمة» (#1705 c6765416437); split record baloot-state/split-1705.md. Start from the #1705 diff (baloot-state/split-1705/*.diff, sha256 in split-1705.md) and its tests; keep every bypass regression it already has.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-move-id-split-1c
EXPECTED_FILES (same five paths as #1705):
- scripts/move-identity/classify.mjs
- scripts/move-identity/registrations.mjs
- scripts/move-identity/test-level-split.test.mjs
- scripts/move-identity/test-level-splits.mjs
- scripts/verify-move-identity-review.test.mjs
REQUIRED PROPERTY: a moved test receives move credit only when EVERY syntax node in its body and its scaffolding is of a node kind on ONE explicit, closed allowlist in code; any node kind not on the list is LOGIC (fail closed), including all declarations and binding patterns with defaults, every call except direct Vitest expect(...).matcher(...) chains on non-getter operands, new, property access that can invoke a getter, computed keys, spreads, tagged templates and optional chaining. The allowlist is enumerated once and tested: one positive test per allowed kind and one bypass test per excluded family (including the #1705 review probes: destructuring/array-pattern defaults, Error().stack, Date.now()). No name-based semantics.
LIBRARY-FIRST: use the TypeScript compiler API already used by the verifier (record LIBRARY_ADMISSION with the exact API before the first edit).
SAFETY_CHECK: only EXPECTED_FILES; fail closed on anything unknown; no existing regression removed or weakened.
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/verify-move-identity-review.test.mjs; the move-identity suite; npm run lint; git diff --check origin/main. Exit codes in the PR body.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
COMMIT MESSAGE: refactor(move-identity): closed node-kind allowlist for test-level splits (MOVE-ID-SPLIT-1C)
PR: draft; title "refactor(MOVE-ID-SPLIT-1C): closed node-kind allowlist for test-level splits". Body: "Supersedes #1705".
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
