#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Archive autopilot run dirs older than N days (default 3) into one verified tar.gz, then remove only the archived dirs.
# Supervisor 2026-10-30 (owner «سوها»). Never touches live runs: skips dirs younger than N days, dirs with a pgdata/postmaster.pid,
# the current merge slot dir, and any dir used as cwd by a running process.
set -euo pipefail
A=/home/khalid/work/baloot-autopilot3; RUNS=$A/baloot-runs; DAYS=${1:-3}
OUT=/home/khalid/work/baloot-backups/run-archives; mkdir -p "$OUT"
ts=$(date -u +%Y%m%d-%H%M%S); arc=$OUT/baloot-runs-older-${DAYS}d-$ts.tar.gz; list=$OUT/baloot-runs-older-${DAYS}d-$ts.txt
cur=$(awk '{print $2}' $A/baloot-state/current 2>/dev/null || true)
live=$(for p in /proc/[0-9]*; do readlink "$p/cwd" 2>/dev/null; done | grep "^$RUNS/" | cut -d/ -f1-7 | sort -u || true)
cd "$RUNS"
find . -maxdepth 1 -mindepth 1 -type d -mtime +"$DAYS" \( -name 'prep*' -o -name 'merge.*' -o -name 'run*' \) -printf '%P\n' | sort > "$list.all"
: > "$list"
while read -r d; do
  [ -f "$d/pgdata/postmaster.pid" ] && continue
  [ -n "$cur" ] && [ "$RUNS/$d" = "$cur" ] && continue
  echo "$live" | grep -qx "$RUNS/$d" && continue
  echo "$d" >> "$list"
done < "$list.all"; rm -f "$list.all"
n=$(wc -l < "$list"); [ "$n" -gt 0 ] || { echo "nothing to archive"; rm -f "$list"; exit 0; }
tar -czf "$arc" -T "$list"
# verify: every listed dir is present in the archive before deleting anything
tar -tzf "$arc" | cut -d/ -f1 | sort -u > "$list.check"
if ! diff -q <(sort "$list") "$list.check" > /dev/null; then echo "VERIFY FAILED: archive does not contain every dir; nothing deleted"; exit 1; fi
rm -f "$list.check"
while read -r d; do rm -rf -- "$RUNS/$d"; done < "$list"
echo "archived $n dirs -> $arc ($(du -h "$arc" | cut -f1)); list: $list"
echo "$(date -u +%FT%TZ) supervisor: archived $n run dirs older than ${DAYS}d -> $arc (verified, originals removed)" >> $A/baloot-log.txt
