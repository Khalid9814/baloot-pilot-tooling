# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
A = '/home/khalid/work/baloot-autopilot3/'
# 1) watchdog: a slot waiting in the heavy-check queue is not stalled
p = A + 'watchdog.py'; s = open(p).read()
old = '''            if idle > 40:
                alerts[f"stalled-{slot}"] = ("CRIT" if idle > 80 else "WARN", f"slot {slot} produced no output for {idle:.0f} min while running ({what})")'''
assert s.count(old) == 1, 'stalled'
new = '''            # lesson 48: a slot whose current state is "queued for a heavy-check slot" (q_since set above) writes nothing while it
            # waits; that is capacity, not a stall. The queue time is already reported by the slow-slot check.
            if idle > 40 and q_since is None:
                alerts[f"stalled-{slot}"] = ("CRIT" if idle > 80 else "WARN", f"slot {slot} produced no output for {idle:.0f} min while running ({what})")'''
s = s.replace(old, new); open(p, 'w').write(s)

# 2) gate-summary.sh: an infra-only result frees the heavy slot at once instead of re-running inside it
p = A + 'gate-summary.sh'; s = open(p).read()
old = '''  if gate_only_infra "$W/gate.log"; then
    log "local CI gate hit only infrastructure failures (timeout/lock); retrying once without Codex"
    local_gate && { log "local CI gate passed on infra retry"; return 0; }
    gate_only_infra "$W/gate.log" && { log "local CI gate infra failure again; giving up this round without a Codex fix"; return 1; }
  fi'''
assert s.count(old) == 1, 'infra retry'
new = '''  if gate_only_infra "$W/gate.log"; then
    # Lesson 48 (slot 1 queued 86 min): the in-place retry kept the heavy-check slot for a second 40 min run while every other
    # slot waited. An infra-only result now ends the round at once: gate_failed records "(checks-infra" (not a fix round,
    # lesson 41) and the PR re-queues behind the others (fair order, lesson 36).
    log "local CI gate hit only infrastructure failures (timeout/lock); freeing the heavy-check slot and re-queueing (no Codex, not a fix round)"
    return 1
  fi'''
s = s.replace(old, new); open(p, 'w').write(s)
open(A + 'rules/standing-lessons.md', 'a').write('48. (2026-11-08, slot 1 queued 86 min) Never retry a timed-out heavy job inside the slot it holds: the retry doubled the hold to 80 min while the other slots starved. An infra-only gate result frees the slot and re-queues the PR (not a fix round). A slot that is waiting in the heavy-check queue is not "stalled".\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T17:20Z ALERT stalled-1 (#1659 queued 86 min): both heavy slots held by in-place INFRA retries (#1647, #1665; gate ~40 min under load, sec04 test alone 13.5 min). ROOT FIX lesson 48: gate_and_fix no longer retries infra inside the slot (frees + re-queues, not counted); watchdog stalled check skips slots queued for a heavy slot.\n')
print('ok')
