#!/bin/bash
# Aqar live auto-review (owner 2026-11-04: «ابيه بدالك بالفحص»). Model Sonnet, timer every 5 min, max 2 concurrent.
# Candidates: open PRs labelled autopilot:prepared (or the merge-slot PR), not autopilot:hold, whose head is not yet
# in baloot-state/sup-reviewed. autopilot:first first. Each review: deterministic sup/fullcheck.sh, then a headless reviewer
# that marks PASS (sup/review.sh --mark) or writes guidance + needs-fix. Pause: touch autoreview/PAUSE.
set -uo pipefail
# Owner-approved 2026-11-06 «اعتمد»: cloud reviewer pool; switch back with: echo local > autoreview/MODE
[ "$(cat /home/khalid/work/baloot-autopilot3/autoreview/MODE 2>/dev/null)" = cloud ] && exec bash /home/khalid/work/baloot-autopilot3/baloot-autoreview-cloud.sh
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview; S=$A/baloot-state; R=Khalid9814/baloot-platform
mkdir -p "$AR/done" "$AR/logs" "$AR/fullcheck"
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
  case ",$l," in *,autopilot:prepared,*|*,autopilot:ready,*) ;; *) continue;; esac
  # The merge-slot PR was already approved (merge gate --check); its slot-side merge with main keeps the net diff, so never re-review it.
  [ "$n" = "$slot" ] && continue
  # Same net diff as an approved head (only main moved): record nothing new, the merge gate --check already accepts it.
  bash "$A/sup/review.sh" "$n" --check > /dev/null 2>&1 && continue
  [ "$(awk -v p="$n" '$1==p{print $2}' "$S/sup-reviewed" 2>/dev/null)" = "$h" ] && continue
  key="$n-$h"
  [ -e "$AR/done/$key" ] || [ -e "$AR/run-$key.lock" ] && continue
  touch "$AR/run-$key.lock"
  log "launch review #$n ${h:0:8}"
  ( exec 8>&-
    fc=$AR/fullcheck/$key.txt
    flock /home/khalid/work/baloot-cache/sup-ci-runner.lock timeout 900 bash "$A/sup/fullcheck.sh" "$n" > "$fc" 2>&1
    prompt=$(sed -e "s/@PR@/$n/g" -e "s/@SHA@/$h/g" -e "s/@SHORT@/${h:0:8}/g" -e "s#@FULLCHECK@#$fc#g" "$AR/review-prompt.md")
    cd /tmp && timeout 3600 claude -p "$prompt" --model sonnet --permission-mode bypassPermissions < /dev/null \
      > "$AR/logs/$key.out" 2>&1; rc=$?
    v=$(grep -oE 'VERDICT (PASS|CHANGES)|STALE' "$AR/logs/$key.out" | tail -1)
    touch "$AR/done/$key"; rm -f "$AR/run-$key.lock"
    log "done review #$n ${h:0:8} rc=$rc ${v:-NO-VERDICT}" ) >/dev/null 2>&1 &
  running=$((running+1)); [ "$running" -ge "$MAX" ] && break
done <<< "$ordered"
