# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, re
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-102.{int(time.time())}")
anchor = ". /home/khalid/work/baloot-autopilot3/premerge.sh\n"
assert s.count(anchor) == 1
s = s.replace(anchor, anchor + '''# Lesson 102 (#1681 escalated on sknana at 13:22Z by the repeat-finding breaker; khalidWorks never saw it): EVERY escalation written
# on sknana is mirrored to khalidWorks (marker + evidence), where the watchdog and the supervisor read them.
mirror_esc() {
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  local p=$1
  { $KW_SSH "cat > /home/khalid/work/baloot-autopilot3/baloot-state/evidence-$p.md" < "$S/evidence-$p.md" \\
    && $KW_SSH "cat > /home/khalid/work/baloot-autopilot3/baloot-state/ESCALATE-$p" < "$S/ESCALATE-$p"; } > /dev/null 2>&1 \\
    || log "PR #$p: could not mirror the escalation to khalidWorks"
}
''')
n = 0
def add(m):
    global n; n += 1
    var = m.group(1)
    return m.group(0) + f'; mirror_esc "${var}"'
s = re.sub(r'> "\$S/ESCALATE-\$(pr|fixpr)"(?![^\n]*mirror_esc)', add, s)
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
102. **(2026-11-09, #1681 escalated on sknana at 13:22Z, unseen on khalidWorks until the watchdog's 5-times warning) Every sknana escalation is mirrored.** Lesson 58 mirrored only the fix-count escalation; the repeat-finding, self-triage and no-change escalations stayed on sknana. prep.sh now calls mirror_esc after every ESCALATE-<pr> write, which copies the marker and the evidence to khalidWorks over the link.
'''
open(p, "w").write(t)
print("ok", n)
