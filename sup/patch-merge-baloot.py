import shutil, time
p = "/home/khalid/work/baloot-autopilot3/baloot.sh"; s = open(p).read()
old = 'gh pr merge "$pr" -R "$R" --squash --admin --delete-branch --match-head-commit "$GATE_SHA"'
assert s.count(old) == 1
new = 'gh pr merge "$pr" -R "$R" --squash --match-head-commit "$GATE_SHA"'
s = s.replace(old, new)
note_anchor = '  if gh pr merge "$pr" -R "$R" --squash --match-head-commit "$GATE_SHA"'
s = s.replace(note_anchor, '''  # Baloot (supervisor 2026-11-07): AGENTS "Other reserved authority" forbids administrative merge overrides and branch deletion,
  # so the Aqar flags --admin and --delete-branch are removed. The merge is head-bound (--match-head-commit) under the standing
  # merge authorization (AGENTS Merge Gate, owner directive #721) after merge_gate passed; repository rulesets still apply.
''' + note_anchor, 1)
shutil.copy(p, p + ".bak-merge" + time.strftime("%H%M")); open(p, "w").write(s); print("ok")
