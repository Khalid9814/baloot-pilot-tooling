# PRIORITY TASK — Test-level split verification, part A2: duplicate registration occurrences (split from #1718, baloot-state/split-1718.md)
REQUEUED: 1
GATE-TASK-MERGED: MOVE-ID-SPLIT-1D-A-PROOF
ISSUE_NUMBER: 1527
TASK_CODE: MOVE-ID-SPLIT-1D-A2
TASK_TITLE: Test-level split verification A2: duplicate registration occurrences with order-independent assignment
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/impl-move-id-split-1d-a2
EXPECTED_FILES:
- scripts/move-identity/test-level-splits.mjs
- scripts/move-identity/test-level-split-duplicates.test.mjs (NEW)
- scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the new test)
REQUIRED PROPERTIES: (F3, owner DAILY-POLISH 2026-11-11) CLOSED-WORLD: every input this verifier classifies is matched against an explicit allowlist of accepted forms; everything else fails closed (rejected, no credit). EXHAUSTIVE NEGATIVE TEST: a generated test enumerates the input kinds (e.g. every ts.SyntaxKind / every TAP or evidence field shape) and asserts each kind outside the allowlist is rejected.
(1) Lift part A's duplicate rejection: retained and moved blocks are selected as a multiset (counts, never set membership).
(2) Occurrence assignment is order-independent and proven: the result never depends on destination iteration order, and a split is accepted iff SOME assignment of source occurrences to outputs makes every output's ordered byte projection exact (use an exact matching/search with a work budget charged through consume(); no greedy choice). Every source occurrence is assigned exactly once across all destinations and source groups; ambiguous cross-source ownership fails closed.
(3) Inter-registration bytes and executable gaps are checked against the actual output partitions.
MANDATORY TESTS: every duplicate probe from #1718's review threads (PRRT_kwDOSYPzxs6187eR, 619USd, 619qKp, 61-Br9, 61-1cD) as regressions, each run with all destination iteration orders; [A,A,B]->[A,B]+[A]; [A,A,B]->[A]+[A,B]; [A,B,A]->[A,B]+[A]; [A,X,B,X]->[A]+[X,B]+[X] valid in both orders; negatives: extra duplicate copy, duplicate dropped, cross-source shared destination, hook between duplicates dropped; a reversed 6000-registration performance case within budget.
LIBRARY-FIRST: record LIBRARY_ADMISSION (phase A, lesson 209) before any code; if an installed library provides the matching, use it.
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no existing test weakened; test files <= 600 lines; ~250 logic lines; PR <= 1000 changed lines.
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/move-identity/test-level-split-duplicates.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: heavy local gate in fix rounds (lessons 228/231/234: owner light-gate paths are Dependabot and after two local timeouts; the general exception waits for point (20a)); merge slot relies on GitHub CI (owner 2026-11-09).
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: feat(move-identity): duplicate occurrences in test-level splits (MOVE-ID-SPLIT-1D-A2)
PR: draft; title "feat(MOVE-ID-SPLIT-1D-A2): duplicate occurrences in test-level splits". Body cites baloot-state/split-1718.md.

SCOPE ADJUSTMENT (post-#1725 Codex dry run + Claude supervisor agreement, #1527 c6801852181): EXPECTED_FILES also includes scripts/move-identity/test-level-split.test.mjs (existing assertions that this slice's change must update; no test deleted or weakened).
