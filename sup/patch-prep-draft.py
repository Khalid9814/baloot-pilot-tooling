import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read()
shutil.copy(p, p.replace("prep.sh", f"bak-prep.sh.72.{int(time.time())}"))
old = '  log "fixing PR #$fixpr (round $((cnt + 1)), effort ${EFFORT:-medium}) in $W"\n'
new = old + ('  # Lesson 72 (owner 2026-11-09: CI cost very high): a PR being fixed must be a DRAFT, or every fix push runs all heavy lanes on\n'
             '  # GitHub (#1659 stayed ready: 53 runs/day). Only the merge slot marks a PR ready, at its turn.\n'
             '  [ "$(gh pr view "$fixpr" -R "$R" --json isDraft --jq .isDraft 2>/dev/null)" = false ] && \\\n'
             '    gh pr ready "$fixpr" -R "$R" --undo > /dev/null 2>&1 && log "PR #$fixpr: was ready while being fixed; converted back to draft (CI cost)"\n')
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
