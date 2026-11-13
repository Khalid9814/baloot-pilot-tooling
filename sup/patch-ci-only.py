# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, shutil, time
p = "/home/khalid/work/baloot-autopilot3/gate.sh"
s = open(p).read()
anchor = "  local rc t0=$SECONDS l got= waited=0\n"
assert s.count(anchor) == 1
add = anchor + '''  # Owner exception (#1527 c6699296350): a PR with baloot-state/github-ci-only-<N> runs only light local
  # checks; heavy lanes are judged by GitHub CI after push. No heavy-check slot is taken.
  local _cp=${pr:-${fixpr:-${adopt:-}}} _cb
  if [ -n "$_cp" ] && [ -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ]; then
    _cb=$(git merge-base origin/main HEAD)
    { echo "### light gate (owner exception #1527 c6699296350: heavy lanes on GitHub CI)"; git diff --check "$_cb" HEAD; } > "$W/gate.log" 2>&1
    if git diff --check "$_cb" HEAD >/dev/null 2>&1; then log "PR #$_cp light gate passed; heavy checks left to GitHub CI (owner exception)"; return 0; fi
    echo "### FAILED: git diff --check" >> "$W/gate.log"; log "PR #$_cp light gate failed (git diff --check)"; return 1
  fi
'''
shutil.copy(p, p + ".bak-" + time.strftime("%H%M"))
open(p, "w").write(s.replace(anchor, add))
print("ok")
