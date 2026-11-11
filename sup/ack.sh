#!/bin/bash
# Supervisor 2026-11-08 (lesson 39): acknowledge a watchdog alert. Writes "<key> <until-epoch> <reason>" to ALERTS.ack.
# The second field is the EXPIRY; hand-written acks used the current time and expired at once (cycling-1659 re-alerted).
# Usage: ack.sh <key> <hours 1-24> <reason...>   (for cycling-<pr> keys include "rounds=<n>" in the reason)
set -euo pipefail
S=/home/khalid/work/baloot-autopilot3/baloot-state
key=${1:?key}; h=${2:?hours}; shift 2; reason="$*"
[[ "$key" =~ ^[a-z]+-[0-9A-Za-z_-]+$ ]] || { echo "bad key $key" >&2; exit 2; }
[[ "$h" =~ ^[0-9]+$ ]] && [ "$h" -ge 1 ] && [ "$h" -le 24 ] || { echo "hours must be 1-24" >&2; exit 2; }
[ -n "$reason" ] || { echo "reason required" >&2; exit 2; }
case "$key" in cycling-*) [[ "$reason" =~ rounds=[0-9]+ ]] || { echo "cycling ack needs rounds=<n>" >&2; exit 2; } ;; esac
# Lesson 98 (owner 2026-11-09 «فيه خلل»: #1688 SPLIT alert acked at 12:47 instead of splitting): a cycling alert that says SPLIT
# can only be acked once baloot-state/split-<pr>.md records the owner-approved split plan.
case "$key" in cycling-*)
  _pr=${key#cycling-}
  if grep -E "CRIT cycling-$_pr .*SPLIT" "$S/ALERTS.log" 2>/dev/null | tail -1 | grep -q . && [ ! -s "$S/split-$_pr.md" ] && [ ! -s "$S/owner-continue-$_pr" ]; then  # lesson 123: an owner "continue" is also a decision
    echo "REFUSED: #$_pr has a SPLIT alert (owner rule). Ask the owner (split / continue / stop) and record it: split-$_pr.md or owner-continue-$_pr." >&2; exit 3
  fi ;;
esac
until=$(( $(date +%s) + h * 3600 ))
printf '%s %s %s\n' "$key" "$until" "${reason//$'\n'/ }" >> "$S/ALERTS.ack"
echo "acked $key until $(date -u -d @$until +%FT%TZ)"
