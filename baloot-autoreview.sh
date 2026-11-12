#!/bin/bash
# Aqar live auto-review (owner 2026-11-04: «ابيه بدالك بالفحص»). Model Sonnet, timer every 5 min, max 2 concurrent.
# Candidates: open PRs labelled autopilot:prepared (or the merge-slot PR), not autopilot:hold, whose head is not yet
# in baloot-state/sup-reviewed. autopilot:first first. Each review: deterministic sup/fullcheck.sh, then a headless reviewer
# that marks PASS (sup/review.sh --mark) or writes guidance + needs-fix. Pause: touch autoreview/PAUSE.
set -uo pipefail
# Owner-approved 2026-11-06 «اعتمد»: cloud reviewer pool; switch back with: echo local > autoreview/MODE
[ "$(cat /home/khalid/work/baloot-autopilot3/autoreview/MODE 2>/dev/null)" = cloud ] && exec bash /home/khalid/work/baloot-autopilot3/baloot-autoreview-cloud.sh
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview; S=$A/baloot-state; R=Khalid9814/baloot-platform
mkdir -p "$AR/done" "$AR/logs" "$AR/fullcheck" "$AR/attempts" "$AR/failed"
LOG=$AR/autoreview.log
log(){ echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
exec 8> "$AR/.scan.lock"; flock -n 8 || exit 0
[ -e "$AR/PAUSE" ] && exit 0
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
for l in "$AR"/run-*.lock; do [ -e "$l" ] && [ -n "$(find "$l" -mmin +120)" ] && { log "stale lock $l removed"; rm -f "$l"; }; done
running=$(ls "$AR"/run-*.lock 2>/dev/null | wc -l)
# Full-suite reviews take 30-45 min; allow a third concurrent review only while the machine is not loaded.
MAX=2; load5=$(cut -d" " -f2 /proc/loadavg); awk -v l="$load5" "BEGIN{exit !(l < 12)}" && MAX=3
[ "$running" -ge "$MAX" ] && exit 0
slot=$(awk '{print $1}' "$S/current" 2>/dev/null || true)
rows=$(gh pr list -R $R --state open --limit 60 --json number,headRefOid,labels \
  --jq '.[]|"\(.number) \(.headRefOid) \([.labels[].name]|join(","))"' 2>/dev/null) || exit 0
ordered=$( { printf '%s\n' "$rows" | grep 'autopilot:first'; printf '%s\n' "$rows" | grep -v 'autopilot:first'; } )
while read -r n h l; do
  [ -n "${n:-}" ] || continue
  case ",$l," in *,autopilot:hold,*) continue;; esac
  # The merge-slot PR loses prepared while main-sync creates a new head.
  # It still needs a fresh independent review on that exact head.
  [ "$n" = "$slot" ] || case ",$l," in *,autopilot:prepared,*|*,autopilot:ready,*) ;; *) continue;; esac
  # Same net diff as an approved head (only main moved): record nothing new, the merge gate --check already accepts it.
  bash "$A/sup/review.sh" "$n" --check > /dev/null 2>&1 && continue
  key="$n-$h"
  [ -e "$AR/done/$key" ] || [ -e "$AR/run-$key.lock" ] && continue
  [ -e "$AR/failed/$key" ] && continue
  touch "$AR/run-$key.lock"
  log "launch review #$n ${h:0:8}"
  ( exec 8>&-
    fc=$AR/fullcheck/$key.txt
    flock /home/khalid/work/baloot-cache/sup-ci-runner.lock timeout 900 bash "$A/sup/fullcheck.sh" "$n" > "$fc" 2>&1
    prompt=$(sed -e "s/@PR@/$n/g" -e "s/@SHA@/$h/g" -e "s/@SHORT@/${h:0:8}/g" -e "s#@FULLCHECK@#$fc#g" "$AR/review-prompt.md")
    cd /tmp && timeout 3600 claude -p "$prompt" --model sonnet --permission-mode bypassPermissions < /dev/null \
      > "$AR/logs/$key.out" 2>&1; rc=$?
    v=$(grep -oE 'VERDICT (PASS|CHANGES)|STALE' "$AR/logs/$key.out" | tail -1)
    # CLI output is diagnostic only. Completion requires a durable exact-head
    # verdict on a still-open PR; a failed CLI may have posted it before dying.
    durable=$(python3 "$A/sup/review-evidence.py" --state "$S" --pr "$n" --head "$h" --verdict-only 2>/dev/null) || durable=""
    current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null) || current=""
    complete=""
    if [ "$current" = "open $h" ]; then
      case "$durable" in
        PASS\ *) bash "$A/sup/review.sh" "$n" --mark >> "$LOG" 2>&1 && complete=1 ;;
        CHANGES\ *) complete=1 ;;
      esac
    fi
    if [ -n "$complete" ]; then
      touch "$AR/done/$key"
      log "done review #$n ${h:0:8} rc=$rc $durable"
    else
      echo "$(date -u +%FT%TZ) rc=$rc ${v:-NO-VERDICT}" >> "$AR/attempts/$key"
      count=$(wc -l < "$AR/attempts/$key")
      [ ! -f "$AR/logs/$key.out" ] || cp "$AR/logs/$key.out" "$AR/logs/$key.attempt-$count.out"
      [ ! -f "$fc" ] || cp "$fc" "$AR/fullcheck/$key.attempt-$count.txt"
      log "incomplete review #$n ${h:0:8} attempt=$count rc=$rc ${v:-NO-VERDICT}"
      if [ "$count" -ge 3 ]; then
        touch "$AR/failed/$key"
        printf '%s review-timeout head=%s attempts=%s logs=%s\n' "$n" "$h" "$count" "$AR/logs/$key.out" > "$S/ESCALATE-reviewtimeout-$n"
      fi
    fi
    rm -f "$AR/run-$key.lock" ) >/dev/null 2>&1 &
  running=$((running+1)); [ "$running" -ge "$MAX" ] && break
done <<< "$ordered"
