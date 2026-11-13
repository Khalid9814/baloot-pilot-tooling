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
p = B + "watchdog.py"; s = open(p).read(); shutil.copy(p, p + f".bak-122.{int(time.time())}")
# 1. every prep slot that exists is watched (slot 7 was outside range(1, 7))
old = "for slot in range(1, 7):"
assert s.count(old) == 1
s = s.replace(old, '''_slots = sorted({int(x) for x in re.findall(r"baloot-autopilot-prep@(\\d+)\\.service", sh("systemctl --user list-units 'baloot-autopilot-prep@*' --all --no-legend --plain"))} | set(range(1, 7)))
for slot in _slots:  # lesson 122: derived from the real units (dedicated slot 7 was never watched)''')
# 2. universal stall net
anchor = "# ---- R8 (supervisor 2026-11-08"
assert s.count(anchor) == 1
block = '''# ---- R-STALL (lesson 122, owner «اي مشكلة بالطيار لازم تعالج من جذورها علشان ما ترجع بطريقة اخرى»): ONE net for every way a PR can
# get stuck (a wait that can never end: #1647 arwait 6 h, #1689 expired trial, #1690 missing marker). Any open autopilot PR with no log
# event for too long is reported with its last event, whatever the cause: prepared 60/120 min, needs-fix 120/180 min. CRIT writes
# ESCALATE-stalled-<pr> once. Owner holds, escalated PRs and a GitHub outage are excluded.
if not sh("bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh").startswith("OUTAGE"):
    try:
        _prs = json.loads(sh("gh pr list -R Khalid9814/baloot-platform --state open --limit 200 --json number,labels") or "[]")
    except ValueError:
        _prs = []
    for _p in _prs:
        _lb = {l["name"] for l in _p.get("labels", [])}
        if "autopilot" not in _lb or _lb & {"autopilot:hold", "autopilot:escalated", "hold"}:
            continue
        _n = _p["number"]
        _last = [t for t, msg in events if re.search(rf"#{_n}\\b", msg)]
        if not _last:
            continue
        _age = mins(_last[-1])
        _w, _c = (60, 120) if "autopilot:prepared" in _lb else (120, 180)
        if _age > _c:
            alerts[f"stalled-{_n}"] = ("CRIT", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))}); find the condition it waits on")
            _ef = f"{S}/ESCALATE-stalled-{_n}"
            if not os.path.exists(_ef) and not os.path.exists(_ef + ".handled"):
                open(_ef, "w").write(f"{_n} stalled {_age:.0f} min; labels {sorted(_lb)}\\n")
        elif _age > _w:
            alerts[f"stalled-{_n}"] = ("WARN", f"PR #{_n} has had no pilot event for {_age:.0f} min (labels: {', '.join(sorted(_lb))})")

'''
s = s.replace(anchor, block + anchor)
if "import json" not in s:
    s = s.replace("import re", "import json, re", 1)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
122. **(2026-11-09, owner «اي مشكلة بالطيار لازم تعالج من جذورها علشان ما ترجع بطريقة اخرى») One net for every "stuck" form.** Three PRs got stuck today in three different ways (#1689 expired trial, #1690 missing light-gate marker, #1647 a PASS that could not be re-earned). Fixing each path left the next form open. The watchdog's R-STALL rule now reports ANY open autopilot PR with no pilot event for too long (prepared 60/120 min, needs-fix 120/180 min), with its labels and last event, and escalates at CRIT, whatever the cause. The slot watch now derives the slot list from the real systemd units (dedicated slot 7 was never watched). Rule for the supervisor: after fixing a defect, name its class and add the invariant check that catches every member of the class, not only the instance.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
