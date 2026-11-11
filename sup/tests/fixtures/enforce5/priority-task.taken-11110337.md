# PRIORITY TASK — Test-level split verification A-i: registration discovery and closed statement-kind allowlist (split from #1719, baloot-state/split-1719.md)
ISSUE_NUMBER: 1527
TASK_CODE: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A-i: TypeScript-located registration blocks and a closed top-level statement allowlist (no credit yet)
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/impl-move-id-split-1d-a-r4
REFERENCE: #1719 at b45fda2de1c62200168b9401fe6172cada16f7fc (diff /home/khalid/work/baloot-autopilot3/baloot-state/split-1719/pr1719-full-b45fda2d.diff, sha256 6bff1d7185abdfd1e4c7c52124219901a5002071c034b6cb8656ca7092c50c5f). Take ONLY the discovery/allowlist part and its probes; leave the projection proof to A-ii.
LIBRARY-FIRST: phase A admission (TypeScript compiler API only) before any code (lesson 209).
EXPECTED_FILES: scripts/move-identity/test-level-splits.mjs (discovery + allowlist; the exported split check returns no valid split in this slice), scripts/move-identity/test-level-split-probes.test.mjs, scripts/move-identity/registrations.mjs, scripts/move-identity/classify.mjs (<=600 lines), scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the probe test).
REQUIRED PROPERTIES: (1) registration blocks located with the TypeScript compiler API; (2) every top-level statement of a test file is classified against a CLOSED allowlist (imports, the registration call forms the repo uses, and the prologue forms already accepted on main); every other kind (it.only/describe.only, await/if/for/while/comma/void/labelled/IIFE-wrapped or embedded registrations, anything unknown) is LOGIC; (3) the split verifier grants NO credit in this slice (validSplits always empty) — fail closed.
MANDATORY TESTS: every #1719 review probe for statement kinds (it.only, wrapped/embedded registrations: await, if, for, comma, void, labelled, IIFE), positive cases for each allowed kind; mutation check: remove any allowlist entry or add a wildcard -> a probe fails.
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no existing test weakened; PR <= 1000 changed lines (target ~550); test files <= 600 lines.
VERIFICATION: node --test scripts/move-identity/test-level-split-probes.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: owner CI-cost exception (2026-11-08): light gate locally, heavy checks on GitHub CI.
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): registration discovery and closed statement allowlist (MOVE-ID-SPLIT-1D-A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A): registration discovery and closed allowlist". Body cites split-1719.md and supersedes #1719.
