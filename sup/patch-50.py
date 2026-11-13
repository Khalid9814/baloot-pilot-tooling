# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, time
A = '/home/khalid/work/baloot-autopilot3/'
p = A + 'prep.sh'; s = open(p).read()
old = '''    log "push failed for #$fixpr: $(printf '%s' "$pe" | sed 's/\\x1b\\[[0-9;]*m//g' | tr '\\n' ' ' | head -c 400)"'''
n = s.count(old)
assert n == 2, n
new = old + '''
    # Lesson 50 (#1672: round 4 fixed the finding but the push died in a network outage; the lost round still counted and the PR
    # escalated): a round whose push failed for a NETWORK reason (after gpush's retries) is not counted toward escalation.
    printf '%s' "$pe" | grep -qiE 'Could not resolve host|unable to access|Failed to connect|Connection timed out|Operation timed out|Connection reset|RPC failed|early EOF|remote end hung up' \\
      && { echo "$cnt" > "$S/fixcount-$fixpr"; log "PR #$fixpr: push lost to a network error; this round is not counted"; }'''
s = s.replace(old, new)
open(p, 'w').write(s)

S = A + 'baloot-state/'
with open(S + 'guidance-1672.md', 'a') as f:
    f.write('''

## Supervisor addendum 2026-11-08T17:25Z (after ESCALATE-1672)
Round 4 (sknana, 12:51-15:58Z) worked on this finding but its push failed in a network outage ("Could not resolve host"), so its
work never reached the branch. The finding above is still open at head b5b7c4a5 and is security-related: it must be FIXED, not
accepted. Redo it exactly as the repair guidance says (fail closed on shell-quote glob tokens in downloader groups, mutation tests
for ?query, * and an attacker host that are ACCEPTED at this head and must be REJECTED after the fix; all existing tests green).
Record the fix and the test commands with exit codes in the PR body via .autopilot/pr-body-update.md.
''')
os.rename(S + 'ESCALATE-1672', S + 'ESCALATE-1672.handled-' + time.strftime('%H%M', time.gmtime()))
open(S + 'fixcount-1672', 'w').write('3\n')
open(A + 'rules/standing-lessons.md', 'a').write('50. (2026-11-08, ESCALATE-1672) Work lost to infrastructure is not a failed attempt: a round whose push failed for a network reason (after retries) is not counted toward escalation, and the supervisor refreshes the guidance so the next round redoes the lost fix.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T17:25Z ESCALATE-1672: real security P2 (verifier fail-open on shell-quote glob tokens); round 4 fix lost to network push failure 15:58; guidance stale >180 min -> escalated. Guidance addendum (redo, fix not accept), fixcount 3, re-armed. ROOT FIX lesson 50: network-lost push round not counted.\n')
print('ok')
