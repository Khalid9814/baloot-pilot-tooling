# PRIORITY TASK — Test-level split verification by byte-identical prologue + closed body allowlist (replaces #1708, #1705, #1697, #1692)
TASK_CODE: MOVE-ID-SPLIT-1D
TASK_TITLE: Test-level split verification: byte-identical prologue, closed body allowlist
Decision: owner limit rule (lesson 132); owner «ادمج الصارمة» (#1705 c6765416437); split record baloot-state/split-1708.md. Start from baloot-state/split-1708/pr1708-full-ed353a7a.diff and keep ALL its tests and bypass regressions (including the @jest-environment, @jest-environment-options, block-comment and module-tag probes from the last review).
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-move-id-split-1d
EXPECTED_FILES (same five paths as #1708):
- scripts/move-identity/classify.mjs
- scripts/move-identity/registrations.mjs
- scripts/move-identity/test-level-split.test.mjs
- scripts/move-identity/test-level-splits.mjs
- scripts/verify-move-identity-review.test.mjs
REQUIRED PROPERTIES: (1) the destination file is exactly: the source file's prologue (every byte before the first test registration — comments, directives, imports, scaffolding), byte-identical, followed only by the moved registration blocks, byte-identical, separated by the source's own separators; nothing else (no added comment, directive, tag, import or whitespace). (2) The source after the split keeps that prologue byte-identical and its remaining blocks byte-identical. (3) The destination is in the same directory with the same filename suffix as the source (same test discovery), and the existing unobserved-target check stays. (4) Moved bodies still pass the closed node-kind allowlist. (5) Anything else is LOGIC (fail closed). Delete the surroundings heuristics (directive/comment/tag scanning) that this replaces; keep their regression tests, now passing because the bytes differ.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit (TypeScript compiler API only to locate registration boundaries).
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no regression removed or weakened.
VERIFICATION: node --test scripts/move-identity/test-level-split.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: owner exception for CI-cost work (2026-11-08) applies: light gate locally, heavy checks on GitHub CI.
COMMIT MESSAGE: refactor(move-identity): byte-identical prologue for test-level splits (MOVE-ID-SPLIT-1D)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D): byte-identical prologue for test-level splits". Body: "Supersedes #1708".
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
