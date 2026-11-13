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
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-91.{ts}")
old = '''  if [ "$cnt" -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    gh pr edit'''
new = '''  # Lesson 91 (Aqar item 6): at round 3 and every 3 rounds after, the agent first gets ONE self-triage round; it escalates
  # only if that round says NEEDS SUPERVISOR or the PR fails again afterwards.
  SELFTRIAGE=""; _tri=$(cat "$S/selftriage-$fixpr" 2>/dev/null || echo -9)
  if [ "$cnt" -ge 3 ] && [ $((cnt - _tri)) -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    echo "$cnt" > "$S/selftriage-$fixpr"; SELFTRIAGE=1; log "PR #$fixpr: $cnt fix rounds; self-triage round before escalation (lesson 91)"
  fi
  if [ -z "$SELFTRIAGE" ] && [ "$cnt" -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    gh pr edit'''
assert s.count(old) == 1
s = s.replace(old, new)
old = '''    "checks you can. $GATE_PROMPT Commit your work. Do not push." > "$W/fix.md"
'''
new = old + '''  if [ -n "${SELFTRIAGE:-}" ]; then
    EFFORT=high
    { echo; echo "SELF-TRIAGE ROUND (lesson 91): this PR has failed $cnt fix rounds. BEFORE changing code, write .autopilot/self-triage.md:"
      echo "for each earlier failure (fix-evidence.md, supervisor-guidance.md, the PR review threads and the CI history) give the failing check, the"
      echo "cause class (code defect / test expectation / environment-infra / missing scope / contradictory finding / owner game-rule decision)"
      echo "and why the previous fix did not hold. Then fix the ROOT cause in this round. If the root cause needs an owner decision, a path outside"
      echo "EXPECTED_FILES, or contradicts a supervisor ruling, write a line starting 'NEEDS SUPERVISOR:' with the exact reason and change nothing."; } >> "$W/fix.md"
  fi
'''
assert s.count(old) == 1
s = s.replace(old, new)
old = '''    codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
'''
new = old + '''    if [ -n "${SELFTRIAGE:-}" ] && grep -q '^NEEDS SUPERVISOR:' .autopilot/self-triage.md 2>/dev/null; then
      { cat "$S/evidence-$fixpr.md"; echo; echo "## Self-triage (round $((cnt + 1)))"; cat .autopilot/self-triage.md; } > "$S/evidence-$fixpr.md.tmp" && mv "$S/evidence-$fixpr.md.tmp" "$S/evidence-$fixpr.md"
      gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
      echo "$fixpr selftriage $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"
      log "PR #$fixpr: self-triage says NEEDS SUPERVISOR; escalated"
      wake_sup "esc-$fixpr" "PR #$fixpr self-triage NEEDS SUPERVISOR: $(grep -m1 '^NEEDS SUPERVISOR:' .autopilot/self-triage.md | cut -c1-200). Evidence: baloot-state/evidence-$fixpr.md"
      exit 0
    fi
'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
91. **(2026-11-09, Aqar transfer item 6) Self-triage before escalation.** At fix round 3 (and every 3 rounds after), the PR first gets one high-effort self-triage round: the agent writes .autopilot/self-triage.md classifying every earlier failure and why the previous fix did not hold, then fixes the root cause. It escalates at once only if it writes NEEDS SUPERVISOR (owner game-rule decision, path outside EXPECTED_FILES, conflict with a supervisor ruling); otherwise escalation happens only if the PR fails again after the triage round.
'''
open(p, "w").write(s)
print("ok")
