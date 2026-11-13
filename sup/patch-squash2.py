# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"; s = open(p).read()
old1 = '  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ]; then\n    log "PR #$fixpr fix round $((cnt + 1)) produced no change"'
assert s.count(old1) == 1
new1 = '''  # Supervisor 2026-11-07: an already-done squash (one commit on origin/main carrying the Codex trailers) retires the marker,
  # wherever the squash ran (the marker is synced kW -> sknana, so a sknana squash cannot delete the kW copy).
  if [ -e "$S/squash-$fixpr" ] && [ "$(git rev-list --count origin/main..origin/$br 2>/dev/null)" = 1 ] && \\
     git merge-base --is-ancestor origin/main "origin/$br" && git log -1 --format=%B "origin/$br" | grep -qx "Authored-by-agent: Codex"; then
    rm -f "$S/squash-$fixpr"; log "PR #$fixpr: squash already done on the remote branch; marker retired"
  fi
  # A pending squash marker is work by itself: do not take the no-change exit.
  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] && [ ! -e "$S/squash-$fixpr" ]; then
    log "PR #$fixpr fix round $((cnt + 1)) produced no change"'''
s = s.replace(old1, new1)
shutil.copy(p, p + ".bak-sq2" + time.strftime("%H%M")); open(p, "w").write(s); print("ok")
