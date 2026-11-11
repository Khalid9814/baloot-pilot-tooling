#!/bin/bash
# review finding 11: one clean-runs at a time per host (several slots may start it in the same second)
exec 8>/tmp/baloot-clean-runs.lock; flock -n 8 || exit 0
# Periodic cleanup (owner request 2026-10-23): free disk from finished autopilot run dirs. Run by baloot.sh every 30 min.
# Deletes only repo/ and gitdir/ (the clone + node_modules) inside baloot-runs/<run>/ when:
#  - no running process has its cwd or an open path under that run dir, and
#  - the run dir was not modified in the last 120 minutes.
# Logs and prompts (*.md, *.out, *.log) stay as evidence.
base=/home/khalid/work/baloot-autopilot3/baloot-runs
out=/home/khalid/work/baloot-autopilot3/clean-runs.log
before=$(df --output=avail -BG / | tail -1)
inuse=$(for p in /proc/[0-9]*; do readlink "$p/cwd" 2>/dev/null; { tr '\0' '\n' < "$p/cmdline"; } 2>/dev/null; done | grep -o "$base/[^/ ]*" | sort -u)
n=0; skipped=0
current=$(awk '{print $2}' /home/khalid/work/baloot-autopilot3/baloot-state/current 2>/dev/null)
for d in "$base"/*/; do
  d=${d%/}
  [ "$d" = "$current" ] && { skipped=$((skipped+1)); continue; }
  if echo "$inuse" | grep -qx "$d"; then skipped=$((skipped+1)); continue; fi
  if [ -n "$(find "$d" -maxdepth 1 -newermt '-120 minutes' -print -quit)" ]; then skipped=$((skipped+1)); continue; fi
  [ -e "$d/repo" ] || [ -e "$d/gitdir" ] || continue
  rm -rf "$d/repo" "$d/gitdir" && n=$((n+1))
done
after=$(df --output=avail -BG / | tail -1)
echo "$(date -u +%FT%TZ) cleaned=$n skipped=$skipped avail_before=$before avail_after=$after" >> "$out"

# Daily deep clean (owner order 2026-11-03 «اضفه بس يحذف الملفات التابعة لعقار»): Baloot files only, once per 24h.
#  1. whole baloot-runs/<run> dirs older than 3 days that no process uses;
#  2. worktrees of the Baloot repo under /tmp older than 1 day that no process uses (git worktree remove + prune);
#  3. node_modules cache entries (baloot-cache/node_modules/<name>-<key>) not used for 3 days.
# Never touches anything outside baloot-runs, Baloot-repo worktrees in /tmp, and baloot-cache/node_modules.
stamp=/home/khalid/work/baloot-autopilot3/baloot-state/.last-deep-clean
if [ -z "$(find "$stamp" -mmin -1440 2>/dev/null)" ]; then
  touch "$stamp"
  b2=$(df --output=avail -BG / | tail -1); r=0; w=0; c=0
  for d in "$base"/*/; do
    d=${d%/}
    [ "$d" = "$current" ] && continue
    echo "$inuse" | grep -qx "$d" && continue
    [ -n "$(find "$d" -maxdepth 1 -newermt '-3 days' -print -quit)" ] && continue
    rm -rf "$d" && r=$((r+1))
  done
  repo=/home/khalid/work/baloot-platform
  tmpinuse=$(for p in /proc/[0-9]*; do readlink "$p/cwd" 2>/dev/null; done | grep '^/tmp/' | sort -u)
  for t in $(git -C "$repo" worktree list --porcelain | awk '/^worktree \/tmp\//{print $2}'); do
    [ -n "$(find "$t" -maxdepth 0 -newermt '-1 day' -print -quit 2>/dev/null)" ] && continue
    echo "$tmpinuse" | grep -q "^$t" && continue
    git -C "$repo" worktree remove --force "$t" > /dev/null 2>&1 && w=$((w+1))
  done
  git -C "$repo" worktree prune
  nm=/home/khalid/work/baloot-cache/node_modules
  for e in "$nm"/*/; do
    e=${e%/}
    u="$e/used"; [ -e "$u" ] || u="$e"
    [ -n "$(find "$u" -maxdepth 0 -newermt '-3 days' -print -quit)" ] && continue
    ( exec 6> "$e.rlock"; flock -xn 6 && rm -rf "$e" ) && c=$((c+1))  # deep review: never while a reader copies
  done
  find "$nm" -maxdepth 1 -name '*.lock' -mtime +3 -delete
  # Supervisor 2026-11-08 (lesson 47, sknana: /tmp had 140k entries and ~/.cache/baloot-npm grew without limit): per-PR npm
  # caches (npm_config_cache=/tmp/npm-cache-<pr>) and the shared Baloot npm cache were never cleaned. Remove per-PR caches
  # untouched for a day (none in use: a live run touches its cache) and shared-cache content files older than 7 days.
  # review finding 3: the top dir mtime is ~creation time; a cache is idle only if NOTHING under it changed for a day
  for _nc in /tmp/npm-cache-*/; do
    [ -d "$_nc" ] || continue
    [ -n "$(find "$_nc" -newermt '-1 day' -print -quit 2>/dev/null)" ] && continue
    rm -rf "$_nc"
  done
  [ -d /home/khalid/.cache/baloot-npm ] && find /home/khalid/.cache/baloot-npm -type f -mtime +7 -delete 2>/dev/null
  a2=$(df --output=avail -BG / | tail -1)
  echo "$(date -u +%FT%TZ) deep-clean runs=$r tmp_worktrees=$w nm_cache=$c avail_before=$b2 avail_after=$a2" >> "$out"
fi

# Owner 2026-11-11 DAILY-POLISH P3/P4 (disk 79%): whole run dirs and Baloot /tmp worktrees idle > 24 h and unused, and pilot test
# runners / codex exec older than 6 h whose run is gone (explicit PIDs, SIGTERM). Each removal/kill is logged (sup/reap.py).
timeout 900 /usr/bin/python3 /home/khalid/work/baloot-autopilot3/sup/reap.py orphans disk > /dev/null 2>> "$out"
# lesson 67: sweep stale Baloot test temp dirs (>2h) from /tmp
/home/khalid/work/baloot-autopilot3/sup/tmp-clean.sh
