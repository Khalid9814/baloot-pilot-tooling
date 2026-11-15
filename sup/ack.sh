#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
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
  if grep -E "CRIT cycling-$_pr .*SPLIT" "$S/ALERTS.log" 2>/dev/null | tail -1 | grep -q .; then
    checkpoint="$S/ESCALATE-$_pr"
    count=$(python3 - "$S" "$_pr" "${S%/baloot-state}/sup" <<'REPAIR_ACK_COUNT'
import sys
sys.path.insert(0,sys.argv[3])
from repair_lifecycle.rounds import current
print(current(sys.argv[1],int(sys.argv[2])))
REPAIR_ACK_COUNT
) || exit 3
    resolved=0
    if python3 - "$S" "$_pr" "${S%/baloot-state}/sup" <<'VERIFY_GRANT'
import sys
sys.path.insert(0,sys.argv[3])
from owner_continuation import verify_grant
from pr_lifecycle import load
from pathlib import Path
state=Path(sys.argv[1]);pr=int(sys.argv[2]);row=load(state,pr)
from repair_lifecycle.rounds import current
verify_grant(state,pr,current(state,pr,row),int((state/'fix-round-limit').read_text()) if (state/'fix-round-limit').exists() else 5,row.get('incident_sha256',''))
VERIFY_GRANT
    then resolved=1; fi
    # Split plans are incident records too. A leftover plan from a previous
    # checkpoint cannot acknowledge a newly raised split boundary.
    if [ -s "$S/split-$_pr.md" ] && [ "$S/split-$_pr.md" -nt "$checkpoint" ] &&
       [[ "$count" =~ ^[0-9]+$ ]] && grep -qE "(^|[[:space:]])rounds=$count([^0-9]|$)" "$S/split-$_pr.md"; then resolved=1; fi
    if [ "$resolved" != 1 ]; then
      echo "REFUSED: #$_pr has an unresolved current SPLIT checkpoint (round $count); record its split plan or owner continuation." >&2; exit 3
    fi
  fi ;;
esac
until=$(( $(date +%s) + h * 3600 ))
printf '%s %s %s\n' "$key" "$until" "${reason//$'\n'/ }" >> "$S/ALERTS.ack"
echo "acked $key until $(date -u -d @$until +%FT%TZ)"
