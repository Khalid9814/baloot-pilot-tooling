#!/bin/bash
# Local review controller. The legacy prompt/fullcheck port is tracked separately
# (G035); cloud mode carries the current Baloot review contract.
set -uo pipefail
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
# Preview precedes MODE, mkdir, locks and every publishing child.
if [ "$BALOOT2_SHADOW" != 0 ] || [ -n "${DRYRUN:-}" ]; then
  printf '%s\n' 'local review preview: no collection, publication or dispatch'
  exit 0
fi
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview; S=$A/baloot-state; R=Khalid9814/baloot-platform
[ "$(cat "$AR/MODE" 2>/dev/null)" = cloud ] && exec bash "$A/baloot-autoreview-cloud.sh"
# Shared inventory, input fingerprint and PASS acceptance conditions. Importing
# this file only defines helpers; it never enters the cloud controller.
. "$A/baloot-autoreview-cloud.sh"
mkdir -p "$AR/done" "$AR/logs" "$AR/fullcheck" "$AR/attempts" "$AR/failed"
LOG=$AR/autoreview.log
log(){ echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
exec 8> "$AR/.scan.lock"; flock -n 8 || exit 0
[ -e "$AR/PAUSE" ] && exit 0
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
# The kernel owns job liveness. Lock paths are persistent synchronization inodes,
# never age-expired or unlinked while another process can still hold one.
running=0
for l in "$AR"/run-*.lock; do
  [ -e "$l" ] || continue
  flock -n "$l" true || running=$((running+1))
done
MAX=2; load5=$(cut -d" " -f2 /proc/loadavg); awk -v l="$load5" 'BEGIN{exit !(l < 12)}' && MAX=3
[ "$running" -ge "$MAX" ] && exit 0
slot=$(awk '{print $1}' "$S/current" 2>/dev/null || true)
rows=$(review_candidates 2>/dev/null) || exit 0
ordered=$( { printf '%s\n' "$rows" | grep 'autopilot:first'; printf '%s\n' "$rows" | grep -v 'autopilot:first'; } )

review_changes_ready() {
  local current
  current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$1" --jq '"\(.state) \(.head.sha) \([.labels[].name] | (index("autopilot:needs-fix") != null and index("autopilot:prepared") == null))"') || return 1
  [ "$current" = "open $2 true" ] && [ -s "$S/evidence-$1.md" ] && grep -qF "$2" "$S/evidence-$1.md"
}

while read -r n h l; do
  [ -n "${n:-}" ] || continue
  case ",$l," in *,autopilot:hold,*) continue;; esac
  [ "$n" = "$slot" ] || case ",$l," in *,autopilot:prepared,*|*,autopilot:ready,*) ;; *) continue;; esac
  review_pass_ready "$n" "$h" && bash "$A/sup/review.sh" "$n" --check > /dev/null 2>&1 && continue
  key="$n-$h"
  input=$(review_input "$n") || { log "local review inputs unreadable #$n; deferred"; continue; }
  # A rejected/edited PASS must re-arm even when its commit did not change.
  # A completed CHANGES is spent only while its inputs and repair state stand.
  done_verdict=; done_input=
  [ ! -e "$AR/done/$key" ] || read -r done_verdict done_input < "$AR/done/$key" || true
  if [ "${done_verdict:-}" = CHANGES ] && [ "${done_input:-}" = "$input" ] && review_changes_ready "$n" "$h"; then continue; fi
  if [ -e "$AR/failed/$key" ]; then
    if [ ! -e "$AR/retry-$key" ] && [ "$(cat "$AR/failed/$key")" = "$input" ]; then continue; fi
    rm -f "$AR/failed/$key" "$AR/attempts/$key"
  fi
  exec 7> "$AR/run-$key.lock"; flock -n 7 || { exec 7>&-; continue; }
  log "launch review #$n ${h:0:8}"
  ( exec 8>&-
    fc=$AR/fullcheck/$key.txt
    # Capacity is acquired before the work timeout and never waits indefinitely.
    exec 6> /home/khalid/work/baloot-cache/sup-ci-runner.lock
    if ! flock -n 6; then log "capacity deferred review #$n ${h:0:8}"; exit 0; fi
    rm -f "$AR/retry-$key"
    timeout 900 bash "$A/sup/fullcheck.sh" "$n" > "$fc" 2>&1
    exec 6>&-
    prompt=$(sed -e "s/@PR@/$n/g" -e "s/@SHA@/$h/g" -e "s/@SHORT@/${h:0:8}/g" -e "s#@FULLCHECK@#$fc#g" "$AR/review-prompt.md")
    cd /tmp && timeout 3600 claude -p "$prompt" --model sonnet --permission-mode bypassPermissions < /dev/null \
      > "$AR/logs/$key.out" 2>&1; rc=$?
    v=$(grep -oE 'VERDICT (PASS|CHANGES)|STALE' "$AR/logs/$key.out" | tail -1)
    durable=$(python3 "$A/sup/review-evidence.py" --state "$S" --pr "$n" --head "$h" --verdict-only 2>/dev/null) || durable=""
    current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null) || current=""
    complete=""
    if [ "$current" = "open $h" ]; then
      case "$durable" in
        PASS\ *) review_pass_ready "$n" "$h" && bash "$A/sup/review.sh" "$n" --mark >> "$LOG" 2>&1 && complete=PASS ;;
        CHANGES\ *) review_changes_ready "$n" "$h" && complete=CHANGES ;;
      esac
    fi
    if [ -n "$complete" ] && final_input=$(review_input "$n"); then
      tmp=$(mktemp "$AR/done/.local.XXXXXX") || exit 1
      printf '%s %s\n' "$complete" "$final_input" > "$tmp" && mv -fT "$tmp" "$AR/done/$key" || { rm -f "$tmp"; exit 1; }
      log "done review #$n ${h:0:8} rc=$rc $durable"
    else
      echo "$(date -u +%FT%TZ) rc=$rc ${v:-NO-VERDICT}" >> "$AR/attempts/$key"
      count=$(wc -l < "$AR/attempts/$key")
      [ ! -f "$AR/logs/$key.out" ] || cp "$AR/logs/$key.out" "$AR/logs/$key.attempt-$count.out"
      [ ! -f "$fc" ] || cp "$fc" "$AR/fullcheck/$key.attempt-$count.txt"
      log "incomplete review #$n ${h:0:8} attempt=$count rc=$rc ${v:-NO-VERDICT}"
      if [ "$count" -ge 3 ]; then
        printf '%s\n' "$input" > "$AR/failed/$key"
        printf '%s review-timeout head=%s attempts=%s logs=%s retry=%s\n' "$n" "$h" "$count" "$AR/logs/$key.out" "$AR/retry-$key" > "$S/ESCALATE-reviewtimeout-$n"
      fi
    fi
    # Closing descriptor 7 releases this attempt; the inode remains for all scans.
  ) >/dev/null 2>&1 &
  exec 7>&-
  running=$((running+1)); [ "$running" -ge "$MAX" ] && break
done <<< "$ordered"
exit 0
