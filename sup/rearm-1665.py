# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, time
S = '/home/khalid/work/baloot-autopilot3/baloot-state/'
open(S + 'guidance-1665.md', 'w').write('''# Supervisor guidance for PR #1665 (2026-11-08T19:45Z, after ESCALATE-1665)
The blocker in the evidence is gone: #1675 (the open PR that overlapped package.json) is MERGED (959f2716). A registered
merge-order stack also covers it (#1527 c6722911901: 1675 first, then 1672, 1665, 1647).
1. Merge origin/main. Resolve package.json keeping BOTH sides: main's lifecycle/verifier entries AND this PR's fixture-isolation
   test. Per the earlier guidance, the fixture-isolation test stays in `test:verifier-targets` (which installs the API deps) and is
   NOT added to `test:ci-parity-postgres`. Change nothing else in package.json.
2. Re-run the focused checks for this PR (its own test file, `git diff --check origin/main`) and record exit codes.
3. Update the PR body via .autopilot/pr-body-update.md if the verification section changes.
The previous round ran 6 hours only because of local-gate queue/timeouts fixed today (lessons 41/42/48); it was not a code defect.
''')
if os.path.exists(S + 'ESCALATE-1665'):
    os.rename(S + 'ESCALATE-1665', S + 'ESCALATE-1665.handled-' + time.strftime('%H%M', time.gmtime()))
open(S + 'fixcount-1665', 'w').write('0\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T19:45Z ESCALATE-1665: stale evidence (12:28 conflict vs #1675, now merged); round 4 ran 6h (prep@ TimeoutStartSec 6h killed it at 19:31, pre-fix queue/timeouts) then watchdog released. Guidance: merge main, keep both package.json entries; fixcount 0; re-armed.\n')
print('ok')
