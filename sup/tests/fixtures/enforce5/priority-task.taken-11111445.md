# PRIORITY TASK — Test-level split verification A-ii: byte-identical prologue/remainder projection proof (split from #1719, baloot-state/split-1719.md)
REQUEUED: 1
ISSUE_NUMBER: 1527
TASK_CODE: MOVE-ID-SPLIT-1D-A-PROOF
GATE-TASK-MERGED: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A-ii: byte-identical prologue and source remainder proof on top of A-i (unique registrations only)
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/impl-move-id-split-1d-a-proof
REFERENCE: #1719 at b45fda2de1c62200168b9401fe6172cada16f7fc (diff /home/khalid/work/baloot-autopilot3/baloot-state/split-1719/pr1719-full-b45fda2d.diff, sha256 6bff1d7185abdfd1e4c7c52124219901a5002071c034b6cb8656ca7092c50c5f). Take ONLY the projection proof and its tests, on top of the merged A-i.
LIBRARY-FIRST: phase A admission (TypeScript compiler API only) before any code (lesson 209).
EXPECTED_FILES: scripts/move-identity/test-level-splits.mjs (projection proof), scripts/move-identity/test-level-split.test.mjs, scripts/verify-move-identity-review.test.mjs (ONLY the import line for the new test).
REQUIRED PROPERTIES: as in #1719 (byte-identical prologue, moved blocks byte-identical, same directory and suffix, source remainder byte-identical, inter-block bytes preserved, non-adjacent selection allowed); duplicate registrations -> LOGIC (A2 adds them); still no body credit (fail closed). (F3, owner DAILY-POLISH 2026-11-11) CLOSED-WORLD: every input this verifier classifies is matched against an explicit allowlist of accepted forms; everything else fails closed (rejected, no credit). EXHAUSTIVE NEGATIVE TEST: a generated test enumerates the input kinds (e.g. every ts.SyntaxKind) and asserts each kind outside the allowlist is rejected. LIBRARY NOTE: path handling uses node:path; record it in the phase-A LIBRARY_ADMISSION (the previous attempt stopped with LIBRARY_ADMISSION_MISSING for node:path).
MANDATORY TESTS: the positive and negative projection cases of #1719 (non-duplicate), each review probe as a regression; mutation check of projection() 6 ways (accept duplicates, drop gaps, require adjacency, ignore order, ignore suffix, ignore directory).
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no existing test weakened; PR <= 1000 changed lines (target ~550); test files <= 600 lines.
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/move-identity/test-level-split-probes.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: heavy local gate in fix rounds (lessons 228/231/234: owner light-gate paths are Dependabot and after two local timeouts; the general exception waits for point (20a)); merge slot relies on GitHub CI (owner 2026-11-09).
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): byte-identical prologue/remainder projection proof (MOVE-ID-SPLIT-1D-A-PROOF)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A-PROOF): prologue/remainder projection proof". Body cites split-1719.md and supersedes #1719.
