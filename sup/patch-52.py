# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/sup/selftest.sh'
s = open(p).read()
i = s.index('# 8. lesson 36')
j = s.index('# 9. lesson 34')
new = r'''# 8. lessons 36+52: fair order = aged (>180 min) first, then first-labelled, then oldest wait; starved PRs are never overtaken forever
T8=$(mktemp -d); now8=$(date +%s); echo $(( now8 - 100 )) > "$T8/lastclaim-1647"; echo $now8 > "$T8/lastclaim-1659"; echo $(( now8 - 4*3600 )) > "$T8/lastclaim-1700"
o=$(printf '1659 0\n1685 0\n1647 0\n1675 1\n1700 0\n' | S="$T8" bash "$(dirname "$0")/fair-order.sh"); rm -rf "$T8"
[ "$o" = "1700 1675 1647 1659 1685 " ] && ok "fair order with aging (starved PR promoted)" || bad "fair order ($o)"
'''
s = s[:i] + new + s[j:]
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('52. (2026-11-08, #1679 waited 183 min) Fairness inside a priority group is not enough when the priority group never empties: AGING promotes any PR that waited more than 180 min ahead of every group. A never-claimed PR is timed from when it first entered the queue (firstseen-<pr>), not from now.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T17:50Z ALERT starved-1679 (183 min, normal priority behind a never-empty first group). ROOT FIX lesson 52: fair-order.sh aging (>180 min wait promoted ahead of all groups; firstseen-<pr> for never-claimed; seeded 1683/1685 from log). Hold PRs still skipped by candidate loop. Selftest case 8 updated.\n')
print('ok')
