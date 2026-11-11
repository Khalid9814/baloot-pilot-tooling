# PRIORITY TASK — Test-level split verification, part A (replacement for #1713 after the 5-round split checkpoint)
TASK_CODE: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A: byte-identical prologue and source remainder
Decision: owner limit/size rules; owner «ادمج الصارمة» (#1705 c6765416437); split records baloot-state/split-1712.md and baloot-state/split-1713.md. START from the content of branch origin/codex/impl-move-id-split-1d-a at a8099b605e1a03b5a5eb5dd95a4c42110350a232 (git fetch origin codex/impl-move-id-split-1d-a; the same diff is saved at /home/khalid/work/baloot-autopilot3/baloot-state/split-1713/pr1713-full-a8099b60.diff, sha256 d5a16f7a204bf0cda2aeea8d2c83c5053d715a8998974c83b5c2f96c1d859ee9); apply it to fresh main; it already passed review except the multiplicity finding, then complete every requirement below in ONE round.
WORK_BRANCH: codex/impl-move-id-split-1d-a-r
EXPECTED_FILES:
- scripts/move-identity/test-level-splits.mjs
- scripts/move-identity/test-level-split.test.mjs
- scripts/move-identity/registrations.mjs
- scripts/move-identity/classify.mjs
- scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the new test)
REQUIRED PROPERTIES:
(1) Registration boundaries are located with the TypeScript compiler API.
(2) A destination is accepted only when it is exactly the source prologue (every byte before the first registration), byte-identical, followed only by moved registration blocks, byte-identical, in the same directory and with the same filename suffix. The source keeps its prologue and its remaining blocks byte-identical. Anything else is LOGIC.
(3) Moved bodies are NOT credited in this slice: every body stays LOGIC until part B lands (fail closed).
(4) projection() is occurrence-aware: selection of retained and moved blocks uses counts (multiset), never set membership. [A,A,B] -> retained [A,B] + destination [A] must be a valid split.
(5) Original inter-registration bytes are preserved exactly between selected neighbours, including whitespace and newlines.
(6) Selected blocks may be non-adjacent in the source, e.g. [A,M,B] -> [A,B] + [M].
MANDATORY TESTS (positive):
[A,B,C]->[C]+[A,B]; [A,B,C]->[A,B]+[C]; [A,M,B]->[A,B]+[M]; [A,M,N,B]->[A,B]+[M,N]; [M,A,N]->[A]+[M,N]; [A,A,B]->[A,B]+[A]; [A,A,B]->[A]+[A,B]; [A,B,A]->[A,B]+[A].
MANDATORY TESTS (negative, validSplits.size === 0):
an extra blank line between selected blocks; two selected blocks joined on one line; swapped order; a block duplicated across both outputs; a missing block; an extra copy of a duplicate ([A,A,B] -> [A,A,B]+[A]); a changed body; a missing suffix; an ADDED comment or directive after the last block that is not byte-identical to the source file's own trailing bytes (the source's own epilogue, such as a closing `});` or a trailing comment that a8099b60 already accepts, stays accepted when preserved byte-identical); a different directory; every prologue/directive/comment/tag/discovery probe from the #1708, #1712 and #1713 reviews.
Mutation check: break projection() 6 different ways (set membership instead of counts, drop gaps, require adjacency, ignore order, ignore suffix, ignore directory); each mutation must fail at least one test. Record the results in the PR body.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit (TypeScript compiler API only, to locate registration boundaries).
C21b: the pilot runs the independent Luna pre-review at pre-review (lesson 199). Do not run codex yourself.
SAFETY_CHECK: only EXPECTED_FILES; classify.mjs is at 599 lines in a8099b60 and must stay <= 600 (move code into test-level-splits.mjs instead of growing it); fail closed; no existing regression removed or weakened; the PR stays under 600 changed lines (code + tests).
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: the owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): byte-identical prologue for test-level splits (MOVE-ID-SPLIT-1D-A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A): byte-identical prologue for test-level splits". Body: "Replacement for #1713 (split checkpoint, baloot-state/split-1713.md); slice 1 of the #1712 split".
