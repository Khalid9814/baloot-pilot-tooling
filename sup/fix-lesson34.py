# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md'
lines = open(p).read().split('\n')
lines = [l for l in lines if not l.startswith('34. (2026-11-08, #1659)')]
while lines and lines[-1] == '':
    lines.pop()
lines.append('34. (2026-11-08, #1659) A finding that asks for a PR-description change (LIBRARY_ADMISSION receipts, README_IMPACT, authorship, scope records) is fixed by writing the COMPLETE corrected body to .autopilot/pr-body-update.md (the current body is in .autopilot/pr-body-current.md). The pilot applies it. Never answer such a finding with "no change", and never invent a receipt.')
open(p, 'w').write('\n'.join(lines) + '\n')
L = '/home/khalid/work/codex-tasks/claude-ledger.md'
open(L, 'a').write('- 2026-11-08T13:42Z ROOT FIX lesson 34: fix rounds could not edit the PR body, so body-only findings (#1659 P1 LIBRARY_ADMISSION) looped no-change/escalated. prep.sh now dumps pr-body-current.md, applies pr-body-update.md via gh pr edit --body-file; a body update counts as work. Lesson 33: sknana-draining marker stops kW deferral during the WSL move. #1659 re-armed with guidance (fixcount 0). #1675 r9 no change, r10 running on sknana.\n')
print('ok')
