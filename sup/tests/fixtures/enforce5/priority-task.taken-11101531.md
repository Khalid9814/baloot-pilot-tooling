# PRIORITY TASK — Replace #1683 with a clean-history PR carrying the same B085-1 change (B085-1R)
GATE-MERGED: 1705 1706
REQUEUED: 2
TASK_CODE: B085-1R
TASK_TITLE: B085-1 speed configuration storage on a clean-history branch (supersedes #1683)
Decision: AGENTS.md Root-Cause Fixes + rule "never rewrite published history". #1683 (branch codex/b085-1-speed-config-storage, head 35c4d7674726d4a547f5a6488a9531f7529ee86b) is blocked only because two published commits (ba8bd502, 4e832883) split the required Codex trailers into separate paragraphs (gate.py commit-trailers exits 1). Fixing them needs a history rewrite, which is not authorized, so rounds 6-8 produced no change. Root fix: the same change on a NEW branch from fresh main, with correctly formed commits. The owner resumed this work on 2026-11-10 («رجع 1683»).
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-b085-1r
METHOD: fetch origin/codex/b085-1-speed-config-storage; take the PR's net change against current main (git diff origin/main...that head, after resolving against current main) for EXACTLY the nine EXPECTED_FILES; apply it on WORK_BRANCH; re-verify everything. Do not push to or modify the old branch. No force-push anywhere.
EXPECTED_FILES (exactly the nine #1683 paths):
- apps/api/prisma/migrations/20261108000000_b085_1_speed_admin/migration.sql
- apps/api/prisma/speed-policy.prisma
- apps/api/src/platform/AGENTS.md
- apps/api/src/platform/launch/speed-policy/README.md
- apps/api/src/platform/launch/speed-policy/speed-admin-prisma.real-postgres.spec.ts
- apps/api/src/platform/launch/speed-policy/speed-admin-prisma.ts
- apps/api/src/platform/launch/speed-policy/speed-config.spec.ts
- apps/api/src/platform/launch/speed-policy/speed-config.ts
- apps/api/src/platform/module.json
SCOPE ADJUSTMENT (owner «اعتمد مقدما», #1527 c6764509531): EXPECTED_FILES also includes .github/workflows/b085-speed-admin-real-postgres-ci.yml (NEW dedicated real-PostgreSQL lane following the existing per-spec lane pattern: PostgreSQL service, prisma generate, migrate deploy, run ONLY speed-admin-prisma.real-postgres.spec.ts with zero skips, least-privilege permissions) and .github/workflows/ci-ready.yml (ONLY the uses: caller and its -required result job for this lane, existing pattern). Any other .github change stays owner-reserved. Contract tests that pin ci-ready.yml lane lists, found by git grep, are in scope only for adding this lane.
CONSTRAINTS (HIGH risk, unchanged from #1683): dormant storage only; no route, caller, active pointer, publication or runtime wiring; no apps/api/src/game/** import; timers stay server-authoritative; sealed revisions and audit facts append-only; active hands keep the configuration they started with. Any game-rule decision (default speed values, when a version takes effect, per-room overrides) -> stop with NO_TASK naming it (owner-reserved). Each file <= 600 lines; no oversized file grows.
LIBRARY-FIRST: record LIBRARY_ADMISSION per rules/library-docs.md before the first edit (.autopilot/B085-1R-libadmit.md).
SAFETY_CHECK: only EXPECTED_FILES changed; gate.py commit-trailers exits 0 on every commit of WORK_BRANCH; no test weakened; hidden-information, server authority, stateVersion, timer authority and rules_version unaffected.
VERIFICATION: gate.py commit-trailers; the speed-policy specs (pure + real PostgreSQL via the local fixture, prisma generate first); npm run lint; git diff --check origin/main. Exit codes in the PR body.
COMMIT MESSAGE: feat(speed-policy): audited versioned speed configuration storage (B085-1R), with the required Codex trailers in ONE trailer block.
PR: draft; title "feat(B085-1R): audited versioned speed table configuration storage". Body: carry #1683's Summary/Admission/Risk sections, state "Supersedes #1683 (clean history; same nine paths)".
MERGE POLICY: standing authorization via the merge gate; full HIGH review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: root README unaffected; the module README in EXPECTED_FILES is updated as in #1683.
