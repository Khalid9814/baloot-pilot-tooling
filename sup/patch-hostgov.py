import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read()
old = 'if [ -r "$S/load-level" ]; then\n  read -r gov_level'
new = '# Supervisor 2026-11-07: load-level is written by the khalidWorks governor; it describes kW only. Other hosts (sknana) use their own load5 rule.\nif [ -r "$S/load-level" ] && [ "${BALOOT_HOST:-khalidWorks}" != sknana ]; then\n  read -r gov_level'
assert s.count(old) == 1
shutil.copy(p, p + ".bak-" + time.strftime("%H%M"))
open(p, "w").write(s.replace(old, new))
print("ok")
