# PRIORITY TASK — A-QA: extract the 11 STAB-001A qualification case registrations (#780 chain; unblocks LR-019, then LR-018/LR-020)
GATE-TASK-MERGED: MOVE-ID-SPLIT-1D
TASK_CODE: A-QA-R3
TASK_TITLE: A-QA: STAB-001A qualification case extraction (strict move identity)
Decision: owner priority order R46; admission #1527 c6616512140 (read it fully: gh api repos/Khalid9814/baloot-platform/issues/comments/6616512140 --jq .body) and the prior result's AQA-CHECKER-GAP (fixed by #1645, merged 11-06). Gated behind #1705 (move-identity verifier changes) so the checker it relies on is final.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-a-qa-r3
EXPECTED_FILES:
- apps/api/qualification/stab-001a/stab-001a-qualification.qual-spec.ts
- apps/api/qualification/stab-001a/cases/qualification-cases.ts
- apps/api/qualification/stab-001a/qualification-case.spec-support.ts
- scripts/verify-stab-001a-qualification.test.mjs
- docs/architecture/STAB_001A_QUALIFICATION_HARNESS.md
METHOD: cases under a cases/ segment with a parameterless registration function; shared closed-over values in one sibling context module only if the admission names it (otherwise keep them in spec-support). Strict move identity must classify the move as MOVED with LOGIC=0. If any LOGIC remains, STOP with NO_TASK listing each remaining line and its classifier reason; do NOT change the move checker here.
CONSTRAINTS: the 11 cases keep identical behaviour, order and names; no qualification assertion weakened; qualification still runs where CI runs it today.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit.
REQUIRED PROPERTIES: (F3, owner DAILY-POLISH 2026-11-11) CLOSED-WORLD: every input this verifier classifies is matched against an explicit allowlist of accepted forms; everything else fails closed (rejected, no credit). EXHAUSTIVE NEGATIVE TEST: a generated test enumerates the input kinds (e.g. every ts.SyntaxKind / every TAP or evidence field shape) and asserts each kind outside the allowlist is rejected.
SAFETY_CHECK: only EXPECTED_FILES; move identity LOGIC=0; no test deleted or weakened.
VERIFICATION: strict move identity on the diff (LOGIC=0); node --test scripts/verify-stab-001a-qualification.test.mjs; the STAB-001A qualification spec through the isolated PostgreSQL fixture; npm run lint; git diff --check origin/main.
COMMIT MESSAGE: refactor(stab-001a): extract qualification case registrations (A-QA-R3)
PR: draft; title "refactor(A-QA-R3): extract STAB-001A qualification case registrations".
MERGE POLICY: standing authorization via the merge gate.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: test-harness structure only.

SCOPE ADJUSTMENT (post-#1725 Codex dry run + Claude supervisor agreement, #1527 c6801852181): EXPECTED_FILES also includes scripts/verify-sec04-private-delivery-boundary.classification.test.mjs (existing assertions that this slice's change must update; no test deleted or weakened).
