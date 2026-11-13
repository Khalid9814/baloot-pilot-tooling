# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os
B = "/home/khalid/work/baloot-autopilot3/"
S = B + "baloot-state/"
ts = int(time.time())
p = B + "gate-summary.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-93.{ts}")
old = '''      echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
  else'''
new = '''      echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
    # Lesson 93 (owner 2026-11-09 «اعتمد الفحص الخفيف بعد انقطاعين»): after the 2nd infrastructure-only timeout of this PR, its
    # local gate becomes the light gate; the heavy lanes are judged by the FULL GitHub CI, which stays required before merge.
    local _it; _it=$(( $(cat "$S/infra-timeouts-$pr" 2>/dev/null || echo 0) + 1 )); echo "$_it" > "$S/infra-timeouts-$pr"
    if [ "$_it" -ge 2 ] && [ ! -e "$S/github-ci-only-$pr" ]; then
      echo "owner 2026-11-09 light gate after 2 local timeouts (lesson 93); full GitHub CI still required" > "$S/github-ci-only-$pr"
      log "PR #$pr: 2 local gate timeouts; light local gate from now on, heavy lanes judged by GitHub CI (owner 2026-11-09)"
    fi
  else
    rm -f "$S/infra-timeouts-$pr"'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
for pr in (1647, 1659, 1665, 1672, 1679, 1681):
    f = S + f"github-ci-only-{pr}"
    if not os.path.exists(f):
        open(f, "w").write("owner 2026-11-09 light gate after 2 local timeouts (lesson 93; seeded from today's logs: >=2 infra-only timeouts); full GitHub CI still required\n")
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
93. **(2026-11-09, owner decision «اعتمد الفحص الخفيف بعد انقطاعين») Light local gate after two local timeouts.** gate_failed counts infrastructure-only (timeout/lock) results per PR in baloot-state/infra-timeouts-<pr>; at the 2nd it writes github-ci-only-<pr>, so the PR's local gate is the light gate and its heavy lanes are judged by the full GitHub CI, which remains required at the merge gate (nothing is skipped on GitHub). A real failure resets the counter. Seeded at once for #1647, #1659, #1665, #1672, #1679, #1681 (each had >=2 timeouts on 11-09 across both hosts).
'''
open(p, "w").write(s)
print("ok")
