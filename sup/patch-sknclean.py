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
open(S + '/ALERTS.ack', 'a').write('cycling-1659 %d rounds=9 lesson 34: body-only findings had no channel in fix rounds (prep.sh now applies pr-body-update.md) 2026-11-08 13:42\n' % int(time.time()))

p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()
anchor = 'claim_pr() { if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]'
assert s.count(anchor) == 1
add = '''# Supervisor 2026-11-08 (lesson 35): clean-runs.sh was only started by baloot.sh (merge slot, khalidWorks only), so sknana never
# cleaned and kept 183 finished run dirs (clone + node_modules each) on its HDD. Prep slots on any host other than khalidWorks start it
# with the same 30-min stamp; clean-runs.sh itself skips every run dir a process uses or that changed in the last 120 minutes.
if [ "${BALOOT_HOST:-khalidWorks}" != khalidWorks ] && [ -z "$(find "$S/.last-clean" -mmin -30 2>/dev/null)" ]; then
  touch "$S/.last-clean"; systemd-run --user --collect --unit="baloot-clean-runs-$(date +%s)" bash "$D/clean-runs.sh" > /dev/null 2>&1 || true
fi
'''
s = s.replace(anchor, add + anchor)
open(p, 'w').write(s)

L = '/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md'
open(L, 'a').write('35. (2026-11-08) Every periodic job must run on every host that produces its input. clean-runs.sh was started only by the merge slot (khalidWorks), so sknana piled up 183 finished run dirs. Prep slots on sknana now start it too.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T13:50Z ALERT cycling-1659 acked (root = lesson 34, already fixed). ROOT FIX lesson 35: clean-runs.sh never ran on sknana (only baloot.sh on kW started it) -> 183 run dirs; prep.sh now starts it on non-kW hosts; manual clean-runs started on sknana now (owner: delete everything merged/finished).\n')
print('ok')
