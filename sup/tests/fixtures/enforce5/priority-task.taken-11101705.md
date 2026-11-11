# PRIORITY TASK — Test-level split verification, part A: registration boundaries and byte-identical prologue (slice 1 of #1712 split)
TASK_CODE: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A: byte-identical prologue and source remainder
Decision: owner limit/size rules; owner «ادمج الصارمة» (#1705 c6765416437); split record baloot-state/split-1712.md (and split-1708.md for the design). Take ONLY the boundary/prologue part of baloot-state/split-1712/pr1712-full-54f5db84.diff.
WORK_BRANCH: codex/impl-move-id-split-1d-a
EXPECTED_FILES:
- scripts/move-identity/test-level-splits.mjs
- scripts/move-identity/test-level-split.test.mjs
- scripts/move-identity/registrations.mjs
- scripts/move-identity/classify.mjs
- scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the new test; supervisor packet correction: the CI consumer belongs to the slice that adds the test)
REQUIRED PROPERTIES: (1) registration boundaries located with the TypeScript compiler API; (2) a destination is accepted only when it is exactly the source prologue (every byte before the first registration) byte-identical, followed only by moved registration blocks byte-identical, same directory and filename suffix; the source keeps its prologue and remaining blocks byte-identical; anything else is LOGIC; (3) moved bodies are NOT yet credited in this slice: every body is LOGIC until part B lands (fail closed), so this slice alone never grants move credit wrongly; (4) tests for every prologue/directive/comment/tag/discovery probe from the #1708 and #1712 reviews, now rejected because bytes differ.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit (TypeScript compiler API only to locate registration boundaries).
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no existing regression removed or weakened; the PR stays under 600 changed lines (code + tests).
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): byte-identical prologue for test-level splits (MOVE-ID-SPLIT-1D-A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A): byte-identical prologue for test-level splits". Body: "Slice 1 of the #1712 split".
