# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
t = int(time.time())
# --- #3 one heavy gate per host (owner 2026-11-09 «اعتمد ال5 كلها ونقيس الاثر») ---
g = "/home/khalid/work/baloot-autopilot3/gate.sh"
s = open(g).read(); shutil.copy(g, g.replace("gate.sh", f"bak-gate.sh.75.{t}"))
old = '    for l in /home/khalid/work/baloot-autopilot3/.gate.lock /home/khalid/work/baloot-autopilot3/.gate.lock.2; do\n'
new = ('    # Lesson 75 item 3: ONE heavy gate per host by default (two competing gates both hit the 2400 s timeout). BALOOT_HEAVY_LOCKS=2 restores two.\n'
       '    for l in /home/khalid/work/baloot-autopilot3/.gate.lock $([ "${BALOOT_HEAVY_LOCKS:-1}" -ge 2 ] && echo /home/khalid/work/baloot-autopilot3/.gate.lock.2); do\n')
assert s.count(old) == 1; s = s.replace(old, new)
s = s.replace('log "local gate queued: both heavy-check slots busy (two checks at a time)"',
              'log "local gate queued: heavy-check slot busy (${BALOOT_HEAVY_LOCKS:-1} at a time)"')
open(g, "w").write(s)
# --- #4 PostgreSQL data dir in RAM (/dev/shm) when there is room ---
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read(); shutil.copy(p, p.replace("prep.sh", f"bak-prep.sh.75.{t}"))
old2 = '  PGD="$w/pgdata"\n'
new2 = ('  PGD="$w/pgdata"\n'
        '  # Lesson 75 item 4: the throwaway test cluster lives in RAM (/dev/shm) when >= 4 GB is free; $w/pgdata is a symlink so every\n'
        '  # existing path (cleanup loop, unix socket dir) keeps working. Falls back to disk otherwise.\n'
        '  if [ "$(df -Pk /dev/shm 2>/dev/null | awk \'NR==2{print $4}\')" -ge 4194304 ] 2>/dev/null; then\n'
        '    mkdir -p "/dev/shm/baloot-pg/$(basename "$w")" && ln -sfn "/dev/shm/baloot-pg/$(basename "$w")" "$PGD"\n'
        '  fi\n')
assert s.count(old2) == 1; s = s.replace(old2, new2)
old3 = '[ -n "$PGD" ] && rm -rf "$PGD"; PGD=""; }'
new3 = '[ -n "$PGD" ] && { [ -L "$PGD" ] && rm -rf "$(readlink -f "$PGD")"; rm -rf "$PGD"; }; PGD=""; }'
assert s.count(old3) == 1; s = s.replace(old3, new3)
open(p, "w").write(s)
print("ok")
