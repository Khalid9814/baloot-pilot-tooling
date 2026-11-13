# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/mergegate.sh"; s = open(p).read()
old = '  /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$W/repo" --base origin/main || { log "PR #$pr merge held: Baloot local gate failed"; return 1; }\n'
assert s.count(old) == 1
new = '''  # Supervisor 2026-11-07 (root fix, #1676 re-ran the ~25 min full gate on every merge-slot tick for the same head): a PASS is
  # remembered per (PR head sha, origin/main sha). A new head or a moved main re-runs it; a failure is never cached.
  local _main_sha _gp
  _main_sha=$(git -C "$W/repo" rev-parse origin/main 2>/dev/null)
  _gp="$S/gatepass-$pr-$GATE_SHA-$_main_sha"
  if [ -n "$_main_sha" ] && [ -e "$_gp" ]; then
    log "PR #$pr gate: local gate already passed on ${GATE_SHA:0:8} with main ${_main_sha:0:8}; not re-run"
  else
    /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$W/repo" --base origin/main || { log "PR #$pr merge held: Baloot local gate failed"; return 1; }
    [ -n "$_main_sha" ] && touch "$_gp"
  fi
'''
shutil.copy(p, p + ".bak-cache" + time.strftime("%H%M")); open(p, "w").write(s.replace(old, new)); print("ok")
