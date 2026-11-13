#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Lesson 132: owner 2026-11-09 «الحد من الان 5 جولات ثم تقسيم». One decision point: baloot-state/fix-round-limit.
import os
D = "/home/khalid/work/baloot-autopilot3"

def patch(path, pairs):
    t = open(path).read()
    for a, b in pairs:
        assert t.count(a) == 1, (path, a[:60])
        t = t.replace(a, b)
    tmp = path + ".tmp"
    open(tmp, "w").write(t)
    os.chmod(tmp, os.stat(path).st_mode)
    os.replace(tmp, path)

open(D + "/baloot-state/fix-round-limit.tmp", "w").write("5\n")
os.replace(D + "/baloot-state/fix-round-limit.tmp", D + "/baloot-state/fix-round-limit")

patch(D + "/prep.sh", [
    ('  _oc=$(cat "$S/owner-continue-$fixpr" 2>/dev/null || echo 0)\n  if [ "$cnt" -ge 10 ] && [ $((cnt - _oc)) -ge 10 ]; then',
     '  # Lesson 132 (owner 2026-11-09 «الحد من الان 5 جولات ثم تقسيم»): the limit is baloot-state/fix-round-limit (single decision point,\n'
     '  # default 5) and reaching it means SPLIT (owner pre-decided); the supervisor splits without asking. owner-continue-<pr> still extends.\n'
     '  _oc=$(cat "$S/owner-continue-$fixpr" 2>/dev/null || echo 0)\n'
     '  _lim=$(cat "$S/fix-round-limit" 2>/dev/null | tr -dc 0-9); _lim=${_lim:-5}\n'
     '  if [ "$cnt" -ge "$_lim" ] && [ $((cnt - _oc)) -ge "$_lim" ]; then'),
    ('echo "$fixpr owner-checkpoint rounds=$cnt (continue / split / stop?) $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"',
     'echo "$fixpr split-checkpoint rounds=$cnt limit=$_lim: SPLIT (owner rule lesson 132) $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"'),
    ('log "PR #$fixpr: $cnt fix rounds; OWNER CHECKPOINT (lesson 115), paused until the owner decides"',
     'log "PR #$fixpr: $cnt fix rounds (limit $_lim); SPLIT CHECKPOINT (lessons 115/132), paused until the supervisor splits it"'),
    ('"PR #$fixpr reached $cnt fix rounds: OWNER CHECKPOINT (lesson 115). Ask the owner: continue, split or stop. Evidence: baloot-state/evidence-$fixpr.md"',
     '"PR #$fixpr reached $cnt fix rounds (limit $_lim): SPLIT it now (owner rule, lesson 132; no question needed): split-$fixpr.md + slice packets, close as superseded. Evidence: baloot-state/evidence-$fixpr.md"'),
])

patch(D + "/watchdog.py", [
    ("    if n24 < 5:\n        continue\n",
     "    # lesson 132: one decision point with prep.sh (baloot-state/fix-round-limit, owner: 5 rounds then split)\n"
     "    try:\n        lim = int(open(os.path.join(S, 'fix-round-limit')).read().strip() or 5)\n    except Exception:\n        lim = 5\n"
     "    if n24 < max(3, lim - 2):\n        continue\n"),
    ('    sev = "CRIT" if (rev > 4 or n24 >= 9) else "WARN"',
     '    sev = "CRIT" if (rev >= lim or n24 >= lim) else "WARN"'),
    ('("review cycles >4: SPLIT per owner rule" if rev > 4 else "mostly gate/env/no-change: find the shared root cause"))',
     '(f"limit {lim} reached: SPLIT per owner rule (lesson 132)" if sev == "CRIT" else "mostly gate/env/no-change: find the shared root cause"))'),
])

with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
132. **(2026-11-09, owner «الحد من الان 5 جولات ثم تقسيم» after #1688/#1691 each cycled 10 rounds)** Class: a round limit written as a
    literal in two places (prep.sh checkpoint 10, watchdog CRIT 9 / review>4) drifts and asks the owner a question he already answered.
    Rule: baloot-state/fix-round-limit (5) is the single decision point read by prep.sh and watchdog.py; reaching it pauses the PR with
    ESCALATE "split-checkpoint" and the supervisor SPLITS without asking (split-<pr>.md + slice packets + close as superseded).
    Only an explicit owner "continue" (owner-continue-<pr>) extends it. Changing the number needs the owner.
""")
print("ok")
