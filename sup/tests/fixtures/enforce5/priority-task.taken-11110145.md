# PRIORITY TASK — Test-level split verification, part A, unique registrations only (third replacement: #1718 split at the 5-round checkpoint, baloot-state/split-1718.md)
TASK_CODE: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A: byte-identical prologue and source remainder
Decision: owner limit/size rules; owner «ادمج الصارمة» (#1705 c6765416437); split records baloot-state/split-1712.md and baloot-state/split-1713.md. Phase A (pilot, lesson 209): write the LIBRARY_ADMISSION first, before any code (TypeScript compiler API only; record the version from `npm ls typescript`, the exact APIs, the documentation receipt and the calling files). Phase B: use as REFERENCE #1718 at 92f12d6cff58554ee8b005fc4109f7df20e0dd27 (git fetch origin codex/impl-move-id-split-1d-a-r2; diff saved at /home/khalid/work/baloot-autopilot3/baloot-state/split-1718/pr1718-full-92f12d6c.diff). It passed cloud review, pre-review and Luna. Re-apply it to fresh main, then REMOVE duplicate-occurrence assignment: any source, retained file or destination containing two byte-identical registrations is LOGIC (fail closed). Keep the bounded discovery (indexed keys, consume() budget) and every non-duplicate probe and test.
WORK_BRANCH: codex/impl-move-id-split-1d-a-r3
EXPECTED_FILES:
- scripts/move-identity/test-level-splits.mjs
- scripts/move-identity/test-level-split.test.mjs
- scripts/move-identity/test-level-split-probes.test.mjs (NEW, only if the test file would exceed 600 lines; also import it in the CI consumer line)
- scripts/move-identity/registrations.mjs
- scripts/move-identity/classify.mjs
- scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the new test)
REQUIRED PROPERTIES:
(1) Registration boundaries are located with the TypeScript compiler API.
(2) A destination is accepted only when it is exactly the source prologue (every byte before the first registration), byte-identical, followed only by moved registration blocks, byte-identical, in the same directory and with the same filename suffix. The source keeps its prologue and its remaining blocks byte-identical. Anything else is LOGIC.
(3) Moved bodies are NOT credited in this slice: every body stays LOGIC until part B lands (fail closed).
(4) Duplicate registrations are out of scope for this slice: if any source, retained file or destination has two byte-identical registration blocks, the file is LOGIC (fail closed). Part A2 adds duplicate support.
(5) Original inter-registration bytes are preserved exactly between selected neighbours, including whitespace and newlines.
(6) Selected blocks may be non-adjacent in the source, e.g. [A,M,B] -> [A,B] + [M].
MANDATORY TESTS (positive):
[A,B,C]->[C]+[A,B]; [A,B,C]->[A,B]+[C]; [A,M,B]->[A,B]+[M]; [A,M,N,B]->[A,B]+[M,N]; [M,A,N]->[A]+[M,N]; (no duplicate cases).
MANDATORY TESTS (negative, validSplits.size === 0):
an extra blank line between selected blocks; two selected blocks joined on one line; swapped order; a block duplicated across both outputs; a missing block; EVERY duplicate case from #1718's probes ([A,A,B]->[A,B]+[A], [A,X,B,X]->[A]+[X,B]+[X], [A,X]&[B,X] sources sharing one destination, A;X;X;beforeEach;X) must be rejected; a changed body; a missing suffix; an ADDED comment or directive after the last block that is not byte-identical to the source file's own trailing bytes (the source's own epilogue, such as a closing `});` or a trailing comment that a8099b60 already accepts, stays accepted when preserved byte-identical); a different directory; every prologue/directive/comment/tag/discovery probe from the #1708, #1712 and #1713 reviews.
Mutation check: break projection() 6 different ways (accept duplicates, drop gaps, require adjacency, ignore order, ignore suffix, ignore directory); each mutation must fail at least one test. Record the results in the PR body.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit (TypeScript compiler API only, to locate registration boundaries).
C21b: the pilot runs the independent Luna pre-review at pre-review (lesson 199). Do not run codex yourself.
SAFETY_CHECK: only EXPECTED_FILES; classify.mjs is at 599 lines in a8099b60 and must stay <= 600 (move code into test-level-splits.mjs instead of growing it); fail closed; no existing regression removed or weakened; about 300 logic lines; the test file test-level-split.test.mjs stays at most 600 lines (it was 599 in 5bfa9ade: split the tests into a second test file in the same directory and add it to EXPECTED_FILES below if needed); the PR stays at most 1000 changed lines (pilot size gate).
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: the owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): byte-identical prologue for test-level splits (MOVE-ID-SPLIT-1D-A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A): byte-identical prologue for test-level splits". Body: "Replacement for #1718, #1716 and #1713 (split checkpoints, baloot-state/split-1718.md); unique registrations only; duplicates follow in MOVE-ID-SPLIT-1D-A2".
