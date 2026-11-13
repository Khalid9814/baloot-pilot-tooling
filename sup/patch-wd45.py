# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import time
A = '/home/khalid/work/baloot-autopilot3/'
p = A + 'watchdog.py'; s = open(p).read()
anchor = '# ---- R10 (2026-11-08): a prepared PR waiting for the independent cloud review too long'
assert s.count(anchor) == 1
add = '''# ---- R12 (2026-11-08, lesson 45, #1672): a PR left with autopilot:preparing but no live round anywhere (no kW working-<pr>
# file, not in sknana's FRESH working list) is skipped by every slot. Seen stale for 15+ min -> heal it: drop :preparing (the
# needs-fix label stays, so the next free slot takes it) and log. A network outage that also failed the label edit caused it.
try:
    _skw_fresh = (now.timestamp() - os.path.getmtime(S + "/sknana-working.txt")) < 180
    _skw = set(open(S + "/sknana-working.txt").read().split()) if _skw_fresh else None
except OSError:
    _skw = None
for r in allpr:
    labels = {l["name"] for l in r["labels"]}
    n = str(r["number"])
    stamp = S + f"/stale-preparing-{n}"
    live = os.path.exists(S + f"/working-{n}") or _skw is None or n in _skw
    if "autopilot:preparing" not in labels or live:
        if os.path.exists(stamp):
            os.remove(stamp)
        continue
    if not os.path.exists(stamp):
        open(stamp, "w").write(str(int(now.timestamp())))
        continue
    age = (now.timestamp() - int(open(stamp).read().strip() or now.timestamp())) / 60
    if age >= 15:
        sh(f"gh pr edit {n} -R Khalid9814/baloot-platform --remove-label autopilot:preparing > /dev/null 2>&1")
        os.remove(stamp)
        with open(A + "/baloot-log.txt", "a") as f:
            f.write(f"{now.strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] HEALED PR #{n}: autopilot:preparing without a live round for {age:.0f} min; label removed so a slot picks it\\n")

'''
s = s.replace(anchor, add + anchor)
open(p, 'w').write(s)
L = A + 'rules/standing-lessons.md'
open(L, 'a').write('45. (2026-11-08, #1672 starved alert) A round that ends in a failed push is activity (the watchdog counts "push failed for #N"). A PR left with autopilot:preparing and no live round (no working file, not in the fresh sknana list) for 15 min is healed by the watchdog (R12): the label is removed so a slot picks it again.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T16:25Z ALERT starved-1672: round ran on sknana until push failed 15:58 (network) and the label edit failed too -> orphan :preparing. ROOT FIX lesson 45: watchdog counts push-failed as activity; new R12 heals a stale :preparing after 15 min (logged). Acked 2h.\n')
print('ok')
