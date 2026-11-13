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
open(S + 'guidance-1679.md', 'w').write('''# Supervisor guidance for PR #1679 (2026-11-08T18:55Z) — OWNER APPROVED the extra Setup Node step
Owner decision recorded: https://github.com/Khalid9814/baloot-platform/pull/1679#issuecomment-6725651836
The complete .github diff at head 30dae33b (status conditions + the 9-line actions/setup-node step) is approved, bound to
sha256 e5cd43cdd19477c9bcabf7b5fe3111162f5bdadc28934216d0ed330798f8a6bf. DO NOT change any byte under .github: any change voids it.
The only open review finding (unapproved .github bytes) is resolved by this decision. The remaining work is the PR description:
1. Write the COMPLETE corrected body to .autopilot/pr-body-update.md (lesson 34): name the final workflow at this head (its file
   SHA-256 and line count as they are now, not the old 66b0b427/130-line values), describe the Setup Node step and why
   (pinned Node from .baloot-node-version instead of the runner default), link the owner approval above and #1527 c6707351985.
2. Run and record with exit codes: actionlint or the repository workflow validator if present, `git diff --check origin/main`.
3. No code or workflow change in this round.
''')
for f in ('ESCALATE-1679',):
    if os.path.exists(S + f):
        os.rename(S + f, S + f + '.handled-' + time.strftime('%H%M', time.gmtime()))
open(S + 'fixcount-1679', 'w').write('0\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T18:55Z OWNER «وافقت»: #1679 extra Setup Node step approved. Recorded PR c6725651836; marker owner-approved-github-1679 = sha256 e5cd43cd... of full .github diff at 30dae33b. guidance-1679 (body-only round, no .github change), ESCALATE handled, fixcount 0.\n')
print('ok')
