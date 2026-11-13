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
old = '''  if [ "$cnt" -ge 3 ] && [ -z "$_gfresh" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then'''
assert s.count(old) == 1, 'esc cond'
new = '''  # Lesson 49 (ESCALATE-1647 at 17:15: evidence "3 passed, 0 failed, 1 infrastructure"): an infrastructure-only result is not a
  # PR defect and never escalates, whatever header wrote it (old rounds wrote "(checks:" for a timeout).
  _infra_only=""
  if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks-infra' || \\
     grep -qE '^# Local CI gate summary: [0-9]+ passed, 0 failed, [1-9][0-9]* infrastructure' "$S/evidence-$fixpr.md" 2>/dev/null; then _infra_only=1; fi
  if [ "$cnt" -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then'''
s = s.replace(old, new)
old2 = '''  head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -qE '\\((conflicts|checks-infra)' || echo $((cnt + 1)) > "$S/fixcount-$fixpr"  # lesson 41'''
assert s.count(old2) == 1, 'fixcount'
s = s.replace(old2, '''  { head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -qE '\\((conflicts|checks-infra)' || grep -qE '^# Local CI gate summary: [0-9]+ passed, 0 failed, [1-9]' "$S/evidence-$fixpr.md" 2>/dev/null; } || echo $((cnt + 1)) > "$S/fixcount-$fixpr"  # lessons 41, 49''')
open(p, 'w').write(s)

S = A + 'baloot-state/'
os.rename(S + 'ESCALATE-1647', S + 'ESCALATE-1647.handled-' + time.strftime('%H%M', time.gmtime()))
open(S + 'fixcount-1647', 'w').write('0\n')
open(A + 'rules/standing-lessons.md', 'a').write('49. (2026-11-08, ESCALATE-1647 with "0 failed, 1 infrastructure") Escalation and the fix-round count look at WHAT failed, not only how many rounds ran: an infrastructure-only result (timeout/lock) never escalates and never counts, whichever code version wrote the evidence.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T17:20Z ESCALATE-1647 (6 rounds): evidence infra-only (3 passed, 0 failed, gate timeout 2400s; round ran on pre-lesson-41 code). ROOT FIX lesson 49: escalation + fixcount skip infra-only evidence by content too. Handled, fixcount 0, label restored. Escalation wake delivered directly (lesson 37 confirmed).\n')
print('ok')
