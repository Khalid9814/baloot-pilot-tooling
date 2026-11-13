# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os
B = "/home/khalid/work/baloot-autopilot3/"; S = B + "baloot-state/"
# 1. no light gate for the server split, ever (one decision point: light-gate-sync + the 2-timeout writer)
open(S + "no-light-gate-codes", "w").write("SERVER-SPLIT\n")
p = B + "sup/light-gate-sync.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-118.{int(time.time())}")
old = '''  [ -e "$S/github-ci-only-$n" ] && continue
  reason=""'''
new = '''  [ -e "$S/github-ci-only-$n" ] && continue
  # lesson 118: HIGH-risk task families listed in no-light-gate-codes never get the light gate
  _nl=0; for _c in $(cat "$S/no-light-gate-codes" 2>/dev/null); do case "$t" in *"($_c"*) _nl=1 ;; esac; done; [ "$_nl" = 1 ] && continue
  reason=""'''
assert s.count(old) == 1; s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, 0o755); os.replace(tmp, p)
p = B + "gate-summary.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-118.{int(time.time())}")
old = '''    if [ "$_it" -ge 2 ] && [ ! -e "$S/github-ci-only-$pr" ]; then'''
new = '''    local _nlt; _nlt=$(gh pr view "$pr" -R "$R" --json title -q .title 2>/dev/null)
    for _c in $(cat "$S/no-light-gate-codes" 2>/dev/null); do case "$_nlt" in *"($_c"*) _it=0 ;; esac; done  # lesson 118: never for HIGH-risk families
    if [ "$_it" -ge 2 ] && [ ! -e "$S/github-ci-only-$pr" ]; then'''
assert s.count(old) == 1; s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
# 2. queue the first server-split slice (later slices are queued one by one after each merge, by the supervisor, with the same packet)
t = """# PRIORITY TASK — split prisma.service.ts: live-recovery persistence behind the facade (SERVER-SPLIT-PRISMA-1)
GATE-TASK-MERGED: MOVE-ID-SPLIT-1 SPLIT-VERIFY-PV2-1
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
"""
open(S + "priority-queue/08-server-split-prisma-1.md", "w").write(t)
tl = open(B + "rules/standing-lessons.md").read()
tl += '''
118. **(2026-11-09, owner «اعتمد الخطة» #1527 c6747560375) Sensitive server files are split as verbatim moves behind a stable facade, never under the light gate.** baloot-state/no-light-gate-codes lists HIGH-risk task families (SERVER-SPLIT); light-gate-sync.sh and the 2-timeout writer never give them the light gate. Order: prisma.service.ts by domain (live recovery first), then game.gateway.ts by message group; one domain per PR, <= 2,000 moved lines, zero LOGIC from verify:move-identity, gated on MOVE-ID-SPLIT-1 and SPLIT-VERIFY-PV2-1. The supervisor queues the next slice only after the previous one merges.
'''
open(B + "rules/standing-lessons.md", "w").write(tl)
print("ok")
