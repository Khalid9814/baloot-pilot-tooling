# PRIORITY TASK — split prisma.service.ts: live-recovery persistence behind the facade (SERVER-SPLIT-PRISMA-1)
GATE-MERGED: 1710 1714 
GATE-TASK-MERGED: MOVE-ID-SPLIT-1D SPLIT-VERIFY-PV2-1
TASK_CODE: SERVER-SPLIT-PRISMA-1
TASK_TITLE: split prisma.service.ts: live-recovery persistence behind the facade (slice 1 of N)
ISSUE_NUMBER: 1527
Decision: owner 2026-11-09 «اعتمد الخطة», recorded https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6747560375
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/server-split-prisma-1
RISK: HIGH (persistence of live recovery). Full local gate (no light gate), full GitHub CI incl. real-PostgreSQL lanes, full independent review.
GOAL: move the live-recovery persistence methods of apps/api/src/db/prisma.service.ts (persistLiveRecoveryRoom, rollbackLiveRecovery*, settleLiveRecoveryBotDrain and their private helpers) VERBATIM into a new domain module under apps/api/src/platform/persistence/ (follow the existing participation / otp-ledger pattern). PrismaService keeps every public method name and signature; each moved method delegates to the module. No caller changes.
HARD RULES: pure move only — `npm run verify:move-identity -- origin/main HEAD` reports zero LOGIC; no change to server authority, hidden information, stateVersion, timers or rules_version logic; transactions, isolation levels, retry/serialization behaviour and error types unchanged; at most 2,000 moved lines; new files <= 600 lines; lower the file-size baseline entry with the repo command.
EXPECTED_FILES: apps/api/src/db/prisma.service.ts, new file(s) under apps/api/src/platform/persistence/ for live recovery, apps/api/src/platform/module.json and apps/api/src/db/module.json (registration only), scripts/file-size-budget.baseline.json. Record the exact list in the PR body before the first edit.
SAFETY_CHECK: only EXPECTED_FILES; no test changed except registration; no migration/package/workflow change.
VERIFICATION: verify:move-identity (zero LOGIC), npm run build:api, npm --prefix apps/api run typecheck:specs, the live-recovery and prisma specs with vitest against the disposable PostgreSQL, the full local gate, git diff --check origin/main. Exit codes in the PR body.
COMMIT MESSAGE: refactor(SERVER-SPLIT-PRISMA-1): move live-recovery persistence behind the PrismaService facade
PR: draft; title "refactor(SERVER-SPLIT-PRISMA-1): split prisma.service.ts live-recovery persistence (slice 1 of N)".
MERGE POLICY: standing authorization via the merge gate (HIGH risk: full gates).
README_IMPACT: NONE. README_IMPACT_REASON: internal module structure only.
NEXT_TASK: the next domain slice (auth sessions), queued by the supervisor after this one merges.
