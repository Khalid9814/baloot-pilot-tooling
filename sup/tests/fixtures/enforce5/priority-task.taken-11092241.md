# PRIORITY TASK — Approved-library catalog v1 (owner «اعتمد الاتجاه وابدأ بالكتالوج ...» + «نعم للاثنين»)
TASK_CODE: LIB-CATALOG-1
TASK_TITLE: Write the approved-library catalog v1
ISSUE_NUMBER: 1527
Decision: Claude–Sol agreement #1527 c6751586394; owner decisions #1527 c6752776603 (packages/* dependency-free; new-library quality policy).
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-lib-catalog-1
EXPECTED_FILES: docs/devtools/library-catalog.md (NEW, at most 600 lines). Nothing else.
CONTENT (transcribe the agreed record; do not add or drop libraries; do not invent owner intent):
  - Purpose: the list authors consult under AGENTS.md `Library-First Implementation` before writing generic logic.
  - One entry per agreed library (c6751586394 "Agreed" list), each with: need, language, owning manifest, exact lockfile version
    (read it from the lockfile at your base; if it differs from the record, use the lockfile and say so), allowed APIs/options,
    caller scope, banned alternatives, documentation receipt (official docs URL, version, retrieval date), decisions (Claude + Sol, c6751586394).
  - Rules section: packages/* dependency-free (owner c6752776603); new-library quality policy (licence allowlist MIT/ISC/BSD-2/BSD-3/Apache-2.0,
    a release within 12 months, types bundled or @types, no known vulnerabilities) — additive to the dependency-request process.
  - Gaps section: the agreed gap list as dependency-request CANDIDATES (explicitly not approvals).
  - Hotspots section: the agreed hand-written hotspots as follow-up candidates (not done here).
  - Exclusions: only immutable historical evidence and the move-identity frozen corpus; scripts/mg03/** is live tooling.
SAFETY_CHECK: documentation only; no runtime/test/package/lockfile/workflow/governance file changed.
VERIFICATION: npm run lint; git diff --check origin/main; a link check of every relative link in the new file. Exit codes in the PR body.
README_IMPACT: NONE. README_IMPACT_REASON: new subordinate devtools reference; no README-facing fact changes.
MERGE POLICY: standing authorization via the merge gate (independent review + CI); risk HIGH (it steers verifier/security code choices): full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: docs(devtools): add the approved-library catalog v1 (LIB-CATALOG-1)
PR: draft; title "docs(LIB-CATALOG-1): Approved-library catalog v1".
NEXT_TASK: layer 3 (pilot hand-written-logic detector) — supervisor work, not a repo task.
