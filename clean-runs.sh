#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# review finding 11: one clean-runs at a time per host (several slots may start it in the same second)
exec 8>/tmp/baloot-clean-runs.lock; flock -n 8 || exit 0
# Periodic cleanup (owner request 2026-10-23): free disk from finished autopilot run dirs. Run by baloot.sh every 30 min.
# Run/worktree eligibility and deletion are owned by the existing Python reaper
# (idle >24 h, with process references and protected run/worktree exclusions).
A=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
out=$A/clean-runs.log
# One process-reference implementation for both whole runs and worktrees. It
# protects cwd, argv, open descriptors, current, baseline and locked worktrees.
# Consumer/retirement lifetime locking is tracked separately (audit8 F255).
timeout 900 /usr/bin/python3 "$A/sup/reap.py" orphans disk > /dev/null 2>> "$out" || exit $?
if [ -f "$A/sup/lessons/recovery.py" ]; then
  PYTHONPATH="$A/sup" /usr/bin/python3 -B -m lessons.recovery --nonblocking "$A/rules" \
    /home/khalid/work/codex-tasks/sknana-cmd >> "$out" 2>&1 || exit $?
fi

# Daily deep clean (owner order 2026-11-03 «اضفه بس يحذف الملفات التابعة لعقار»): Baloot files only, once per 24h.
# Cache entries not used for 3 days use the existing cache reader lock. Run and
# worktree deletion above always goes through the reaper, never a second loop.
stamp=$A/baloot-state/.last-deep-clean
if [ -z "$(find "$stamp" -mmin -1440 2>/dev/null)" ]; then
  touch "$stamp"
  b2=$(df --output=avail -BG / | tail -1); c=0
  nm=/home/khalid/work/baloot-cache/node_modules
  for e in "$nm"/*/; do
    e=${e%/}
    u="$e/used"; [ -e "$u" ] || u="$e"
    [ -n "$(find "$u" -maxdepth 0 -newermt '-3 days' -print -quit)" ] && continue
    ( exec 6> "$e.rlock"; flock -xn 6 && rm -rf "$e" ) && c=$((c+1))  # deep review: never while a reader copies
  done
  # Supervisor 2026-11-08 (lesson 47, sknana: /tmp had 140k entries and ~/.cache/baloot-npm grew without limit): per-PR npm
  # caches (npm_config_cache=/tmp/npm-cache-<pr>) and the shared Baloot npm cache were never cleaned. Remove per-PR caches
  # untouched for a day (none in use: a live run touches its cache) and shared-cache content files older than 7 days.
  # review finding 3: the top dir mtime is ~creation time; a cache is idle only if NOTHING under it changed for a day
  # Legacy temporary caches have unknown ownership and are retained. Owned
  # resources retire through the same exclusive lifetime protocol as gate tmp.
  python3 "$A/sup/resource_lifetime.py" sweep || exit $?
  [ -d /home/khalid/.cache/baloot-npm ] && find /home/khalid/.cache/baloot-npm -type f -mtime +7 -delete 2>/dev/null
  a2=$(df --output=avail -BG / | tail -1)
  echo "$(date -u +%FT%TZ) deep-clean nm_cache=$c avail_before=$b2 avail_after=$a2" >> "$out"
fi

# lesson 67: temporary resource sweep (ownership/lifetime repair is cross-batch F260).
"$A/sup/tmp-clean.sh"
