#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
set -euo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
S=${BALOOT_STATE:-$A/baloot-state}
W=/home/khalid/work
CENTRAL_CODE_ROOT=$W/baloot-autopilot3
CENTRAL_STATE=$W/ap3-landed/runtime/baloot-state
if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
  # Consumption performs a fresh authoritative pull. A failed pull grants no waiver.
  ${KW_SSH:?central transport required} "python3 '$CENTRAL_CODE_ROOT/sup/sync_dispatch.py' \"python3 '$CENTRAL_CODE_ROOT/sup/decision_inventory.py' snapshot '$CENTRAL_STATE'\"" |
    python3 "$A/sup/decision_inventory.py" reconcile "$S"
else
  PYTHONDONTWRITEBYTECODE=1 python3 -B "$A/sup/decision_inventory.py" publish-current "$S"
fi
