# PRIORITY TASK — Test-level split verification A-i (r5): registration discovery with a RECURSIVE closed allowlist (split from #1721, baloot-state/split-1721.md)
ISSUE_NUMBER: 1527
TASK_CODE: MOVE-ID-SPLIT-1D-A
TASK_TITLE: Test-level split verification A-i: TypeScript-located registration blocks and a closed allowlist applied recursively to every statement and expression (no credit yet)
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/impl-move-id-split-1d-a-r5
REFERENCE: #1721 at 3d579c5625cd09e81ce84599a1a2205f9a876a34 (diff /home/khalid/work/baloot-autopilot3/baloot-state/split-1721/pr1721-full-3d579c56.diff, sha256 dce4ed3641f0cfea96da05bdb0907e295b4f8aa2652339ea8b0d187d44b35957). Reuse its registration discovery, probes and tests; replace the classification design as required below.
WHY A NEW DESIGN (split-1721.md): #1716, #1718, #1719 and #1721 each spent their rounds on new bypasses of one defect class. The "allowlist" accepted a prologue declaration and then checked its initializer against a DENYLIST of executing node kinds (call, new, await, yield, tagged template ...). Every round found another kind the denylist missed: ++/--, assignment and compound assignment, delete, computed access, aliased imports, import-equals. A denylist can never be complete.
LIBRARY-FIRST: phase A admission (TypeScript compiler API only) before any code (lesson 209).
EXPECTED_FILES: scripts/move-identity/test-level-splits.mjs (discovery + allowlist; the exported split check returns no valid split in this slice), scripts/move-identity/test-level-split-probes.test.mjs, scripts/move-identity/registrations.mjs, scripts/move-identity/classify.mjs (<=600 lines), scripts/verify-move-identity-review.test.mjs (ONLY the import line that makes CI run the probe test).
REQUIRED PROPERTIES:
(1) Registration blocks are located with the TypeScript compiler API. Registration callee bindings are resolved through the compiler's symbol/import information. Every import form is either positively recognised (ImportDeclaration named/default/namespace, aliased) or makes the file UNSUPPORTED: ImportEqualsDeclaration, require, dynamic import(), re-exports.
(2) A statement or expression is INERT only if EVERY node in its subtree is of a kind in one explicit CLOSED list of inert syntax kinds, such as:
  - literals;
  - identifiers read but never written;
  - object/array literals of inert members;
  - arrow/function expressions that are not invoked;
  - type-only syntax;
  - non-computed property reads of inert bases.
(3) Any node kind not in that list makes the statement LOGIC, or the file UNSUPPORTED. This includes calls, new, await, yield, tagged templates, ++/--, every assignment operator, delete, void, comma, conditional, computed access, getters via access, spread of unknown values and any future syntax. No denylist anywhere.
(4) The split verifier grants NO credit in this slice (validSplits always empty); fail closed.
MANDATORY TESTS:
- every probe from the #1716, #1718, #1719 and #1721 reviews (including counter++, ++counter, counter = 9, counter += 1, delete fixture.value, import x = require('vitest'), aliased and computed registrations, it.only, and wrapped or embedded registrations);
- positive cases for each inert kind;
- a generated test that walks ts.SyntaxKind and asserts that every kind NOT in the inert list is classified non-inert, so a new kind fails closed by construction;
- a mutation check: adding any kind to the inert list without a test, or adding a wildcard, makes a test fail.
SAFETY_CHECK: only EXPECTED_FILES; fail closed; no existing test weakened; PR <= 1000 changed lines (target ~550); test files <= 600 lines.
VERIFICATION: node --test scripts/move-identity/test-level-split-probes.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
LOCAL GATE: owner CI-cost exception (2026-11-08) and owner global light gate (20a), claude-ledger 2026-11-11: light gate locally, heavy checks on GitHub CI.
MERGE POLICY: standing authorization via the merge gate; full review rules (verifier path).
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: verifier tooling only.
COMMIT MESSAGE: refactor(move-identity): registration discovery with recursive closed allowlist (MOVE-ID-SPLIT-1D-A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1D-A): registration discovery, recursive closed allowlist". Body cites split-1721.md and supersedes #1721.
