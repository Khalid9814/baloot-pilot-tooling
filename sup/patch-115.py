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
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-115.{int(time.time())}")
old = '''  # Lesson 91 (Aqar item 6): at round 3 and every 3 rounds after'''
new = '''  # Lesson 115 (owner closed #1681 after 32 rounds / 2 days): fresh supervisor guidance kept resetting the round-3 escalation, so a PR
  # could cycle without limit. HARD OWNER CHECKPOINT: every 10 fix rounds the PR stops and asks the owner (continue / split / stop),
  # whatever guidance exists. baloot-state/owner-continue-<pr> (written only after the owner says continue) holds the round count it was
  # granted at; the next checkpoint is 10 rounds later.
  _oc=$(cat "$S/owner-continue-$fixpr" 2>/dev/null || echo 0)
  if [ "$cnt" -ge 10 ] && [ $((cnt - _oc)) -ge 10 ]; then
    gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
    echo "$fixpr owner-checkpoint rounds=$cnt (continue / split / stop?) $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
    log "PR #$fixpr: $cnt fix rounds; OWNER CHECKPOINT (lesson 115), paused until the owner decides"
    wake_sup "ckpt-$fixpr" "PR #$fixpr reached $cnt fix rounds: OWNER CHECKPOINT (lesson 115). Ask the owner: continue, split or stop. Evidence: baloot-state/evidence-$fixpr.md"
    exit 0
  fi
''' + old
assert s.count(old) == 1
s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
115. **(2026-11-09, owner closed #1681 after 32 fix rounds over two days) Every 10 fix rounds the owner decides.** Supervisor guidance kept resetting the round-3 escalation, so #1681 (and #1672 at 15, #1688 at 10) cycled far beyond any useful point. prep.sh now pauses a PR at 10, 20, 30... fix rounds with ESCALATE-<pr> "owner-checkpoint" regardless of guidance; the supervisor asks the owner continue / split / stop, and only an owner "continue" writes baloot-state/owner-continue-<pr> (= the round count) to allow the next 10. Before asking, state the PR's value: a refactor with no product effect is a candidate to stop.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
