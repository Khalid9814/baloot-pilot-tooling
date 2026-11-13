# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import time
S = '/home/khalid/work/baloot-autopilot3/baloot-state'
open(S + '/guidance-1681.md', 'w').write('''# Supervisor guidance for PR #1681 (2026-11-08T14:25Z) - root cause of the build/move-identity loop
Root cause (verified on origin/main): apps/api/tsconfig.json (used by `nest build`) excludes only src/**/*.spec.ts and
src/**/*.test.ts. This pure move puts test code into game.gateway.spec-support.ts, which the PRODUCTION build therefore
compiles (noEmitOnError). The original code lived in a .spec.ts file the build never compiled. So either the build fails
(byte-identical move) or move-identity fails (the default createPrivateGameSnapshot mock you added). Neither side is fixable
inside the current EXPECTED_FILES without breaking the other.

Until the owner decides the scope question (asked 2026-11-08 14:25Z):
1. Do NOT keep the added default `createPrivateGameSnapshot` mock as a silent change; do not edit tests to satisfy the build.
2. Restore the byte-identical move, and record in the PR body (write .autopilot/pr-body-update.md, lesson 34):
   `SCOPE_UPDATE_REQUIRED: apps/api/tsconfig.json exclude src/**/*.spec-support.ts (test helpers are not production code)`
   with the exact build error lines you observe. Stop there; do not claim the build finding fixed.
''')
t = int(time.time())
open(S + '/ALERTS.ack', 'a').write('cycling-1681 %d rounds=10 root cause: spec-support.ts compiled by production build (tsconfig.json excludes only *.spec.ts) vs byte-identical move; owner scope decision asked 14:25Z\n' % t)
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T14:25Z ALERT cycling-1681 ROOT CAUSE: apps/api/tsconfig.json excludes only *.spec.ts/*.test.ts, so the moved game.gateway.spec-support.ts is compiled by nest build -> build vs move-identity loop. Needs owner scope decision (add exclude src/**/*.spec-support.ts). guidance-1681 written (restore identical move, record SCOPE_UPDATE_REQUIRED, stop). Asked owner.\n')
print('ok')
