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
ts = int(time.time())
# item 10: REQUEUED parser takes only the first number
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-87.{ts}")
for f in ("PRIO_SRC", "PRIO_FILE"):
    old = f"grep -m1 '^REQUEUED:' \"${f}\" | grep -oE '[0-9]+' || echo 0"
    new = f"sed -n 's/^REQUEUED: *\\([0-9]*\\).*/\\1/p' \"${f}\" | head -1"
    s = s.replace(old, new)
assert "grep -oE '[0-9]+' || echo 0" not in s
s = s.replace('rq=$(sed -n', 'rq=$(sed -n')
# default to 0 when empty
s = re.sub(r'(rq=\$\(sed -n [^\n]*?\| head -1\))', r'\1; rq=${rq:-0}', s)
s = s.replace("produced no change twice; escalated", "produced no change twice (ESCALATE-noprogress); escalated")
s = s.replace('"$S/ESCALATE-notask-$(date -u +%m%d%H%M%S)-s$SLOT" && log "priority task produced no change',
              '"$S/ESCALATE-noprogress-$(date -u +%m%d%H%M%S)-s$SLOT" && log "priority task produced no change')
open(p, "w").write(s)
# item 12: bot timing 8 / +10 / +15 in the merge gate
p = B + "mergegate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-87.{ts}")
old_a = 'elif [ ! -e "$S/botreq2-$GATE_SHA" ] && [ -n "$(find "$S/botreq-$GATE_SHA" -mmin +25)" ]; then'
new_a = 'elif [ ! -e "$S/botreq2-$GATE_SHA" ] && [ -n "$(find "$S/botreq-$GATE_SHA" -mmin +8)" ]; then'
old_b = '''        log "PR #$pr gate: Codex bot silent 25 min on ${GATE_SHA:0:8}; review re-requested once"
      elif [ -e "$S/botreq2-$GATE_SHA" ] && [ -n "$(find "$S/botreq2-$GATE_SHA" -mmin +40)" ] && [ ! -e "$S/botesc-$GATE_SHA" ]; then'''
new_b = '''        log "PR #$pr gate: Codex bot silent 8 min on ${GATE_SHA:0:8}; review re-requested (lesson 87: measured p90 3.9 min)"
      elif [ -e "$S/botreq2-$GATE_SHA" ] && [ ! -e "$S/botreq3-$GATE_SHA" ] && [ -n "$(find "$S/botreq2-$GATE_SHA" -mmin +10)" ]; then
        gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq3-$GATE_SHA"
        log "PR #$pr gate: Codex bot silent 10 min after re-request on ${GATE_SHA:0:8}; third request"
      elif [ -e "$S/botreq3-$GATE_SHA" ] && [ -n "$(find "$S/botreq3-$GATE_SHA" -mmin +15)" ] && [ ! -e "$S/botesc-$GATE_SHA" ]; then'''
assert s.count(old_a) == 1 and s.count(old_b) == 1
s = s.replace(old_a, new_a).replace(old_b, new_b)
open(p, "w").write(s)
print("ok")
