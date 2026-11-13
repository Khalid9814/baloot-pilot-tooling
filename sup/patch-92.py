# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
ts = int(time.time())
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-92.{ts}")
old = '''    if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks'; then
      log "PR #$fixpr: no code cause found; re-queued so the checks run again"; mark_prepared "$fixpr"; exit 0
    fi'''
new = '''    # Lesson 92 (owner 2026-11-09 "how did it find nothing?!", #1688): a no-change round is NOT proof of a transient failure.
    # #1688's evidence held "AssertionError ... expected /^on:\\n  pull_request:/m" (the PR's own workflow change) and the round
    # re-ran ALL heavy CI on the same head and failed the same way. Re-run CI only when the evidence shows NO test/assertion failure.
    if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks'; then
      if grep -qE 'AssertionError|ERR_ASSERTION|not ok [0-9]|FAIL: |FAILED LANES|_GATE FAIL|Expected:|Tests? +[0-9]+ failed|error TS[0-9]+' "$S/evidence-$fixpr.md"; then
        nc=$(( $(cat "$S/nochange-real-$fixpr" 2>/dev/null || echo 0) + 1 )); echo "$nc" > "$S/nochange-real-$fixpr"
        { echo; echo "## AUTOPILOT NOTE (lesson 92, $(date -u +%FT%TZ)): the previous round changed NOTHING, but the evidence above shows real test/assertion failures on this head. They are caused by this PR until proven otherwise: find which file asserts what, fix the root cause (update the contract/test that encodes the old behaviour ONLY when the PR intentionally changed that behaviour, and say so in the PR body), and re-run that exact test locally."; } >> "$S/evidence-$fixpr.md"
        if [ "$nc" -ge 2 ]; then
          gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
          echo "$fixpr nochange-real $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"; rm -f "$S/nochange-real-$fixpr"
          log "PR #$fixpr: two no-change rounds on real test failures; escalated (lesson 92)"
          wake_sup "esc-$fixpr" "PR #$fixpr: two fix rounds made no change although CI shows real assertion failures (lesson 92). Evidence: baloot-state/evidence-$fixpr.md"
        else
          log "PR #$fixpr: no change, but CI shows real test failures; NOT re-running CI, back to fixing at high effort (lesson 92)"
          gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null
        fi
        exit 0
      fi
      log "PR #$fixpr: no change and no test/assertion failure in the evidence (infrastructure); re-queued so the checks run again"; mark_prepared "$fixpr"; exit 0
    fi'''
assert s.count(old) == 1
s = s.replace(old, new)
# high effort when the last round was a no-change on real failures
old2 = '''  head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts' && EFFORT=medium'''
new2 = old2 + '''
  [ -s "$S/nochange-real-$fixpr" ] && EFFORT=high  # lesson 92'''
assert s.count(old2) == 1
s = s.replace(old2, new2)
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
92. **(2026-11-09, owner: "how did it find nothing?!", #1688) A no-change fix round is not proof of a transient CI failure.** #1688's evidence contained `AssertionError: expected ... to match /^on:\\n  pull_request:/m` (contract tests still asserting the old triggers of workflows the PR moved to workflow_call) and `FAIL: no local main ref` (Ready workflow contracts); the round changed nothing and the pilot re-ran ALL heavy CI on the same head, which failed identically. Now: when the evidence shows any test/assertion failure, a no-change round never re-runs CI; the PR goes back to fixing at high effort with an explicit note, and a second no-change round escalates. CI is re-run only for evidence with no test failure at all (infrastructure).
'''
open(p, "w").write(s)
print("ok")
