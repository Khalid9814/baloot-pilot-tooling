# PRIORITY TASK — part B of the owner-approved #1647 split (owner 2026-11-08 «اعتمد تقسيم 1647»)
GATE-MERGED: 1647
GATE-TASK-MERGED: SPLIT-VERIFY-PV2-1
ISSUE_NUMBER: 1527
TASK_CODE: FIX-MAIN-ARCH-SIDECAR-FIXTURE-B
TASK_TITLE: Add the architecture protocol-schema module and wire the platform-v2 verifier to it (part B of #1647)
Decision: https://github.com/Khalid9814/baloot-platform/pull/1647#issuecomment-6724725531
BASE_BRANCH: main (fresh, after #1647 merged). WORK_BRANCH: codex/fix-main-arch-sidecar-fixture-b
EXPECTED_FILES:
- scripts/architecture-protocol-schema.mjs
- scripts/architecture-protocol-schema.test.mjs
- scripts/verify-platform-v2-architecture.mjs
- scripts/verify-platform-v2-architecture.test.mjs
- package.json (only adding the new test file to the existing test script that runs the architecture verifier tests)
SOURCE MATERIAL (read-only, produced in #1647 before the split; do not copy blindly, re-derive against current main):
- /home/khalid/work/baloot-autopilot3/baloot-state/split-1647/files/scripts/architecture-protocol-schema.mjs and .test.mjs
- /home/khalid/work/baloot-autopilot3/baloot-state/split-1647/pr1647-full-1bbd72dbbb70bf1ccdf1dcb02cd9dcf37d6b8d88.diff
  (sha256 7b107cfb9c5021393c32bbbf65643f464ce7f308ff958a9dfabedbaff5c25ad4) for the verifier wiring as it was.
- The review findings #1647 received about the schema module (gh pr view 1647 --comments) are part of this task: address each.
SUPERVISOR NOTE (2026-11-09T20:00Z, NO_TASK twice: verify-platform-v2-architecture.mjs is 9,925 lines and the file-size budget forbids ANY growth of a file over 600 lines): this task now waits for SPLIT-VERIFY-PV2-1 to merge. Wire the protocol-schema module into the EXTRACTED module under scripts/platform-v2-architecture/ (add it to EXPECTED_FILES in the PR body), so verify-platform-v2-architecture.mjs does not grow; npm run verify:file-size-budget must exit 0.
SAFETY_CHECK: only EXPECTED_FILES change; no runtime/rules/migration/workflow change; no test deleted or weakened; the verifier stays
  a measurement engine (no product imports); git diff --check clean.
VERIFICATION: node --test scripts/architecture-protocol-schema.test.mjs scripts/verify-platform-v2-architecture.test.mjs; the
  verifier's npm script; git diff --check origin/main. Record each with its exit code in the PR body.
LIBRARY_ADMISSION: record every library API used (e.g. the TypeScript compiler API) per AGENTS Library-First, with documentation receipts.
COMMIT MESSAGE: feat(verify): protocol-schema module for the platform-v2 architecture verifier (part B of #1647)
PR: draft; title "verify: protocol-schema module for the architecture verifier (part B of #1647)"; body = summary, split link,
  verification, LIBRARY_ADMISSION, README_IMPACT: NONE (verifier internals) + reason, README_FRESHNESS_STATE.
MERGE POLICY: standing authorization via the merge gate.
NEXT_TASK: none.
README_IMPACT: NONE. README_IMPACT_REASON: internal verifier refactor, no README-facing fact.
