# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read()
old = 'if [ -r "$S/load-level" ]; then\n  read -r gov_level'
new = '# Supervisor 2026-11-07: load-level is written by the khalidWorks governor; it describes kW only. Other hosts (sknana) use their own load5 rule.\nif [ -r "$S/load-level" ] && [ "${BALOOT_HOST:-khalidWorks}" != sknana ]; then\n  read -r gov_level'
assert s.count(old) == 1
shutil.copy(p, p + ".bak-" + time.strftime("%H%M"))
open(p, "w").write(s.replace(old, new))
print("ok")
