# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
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
