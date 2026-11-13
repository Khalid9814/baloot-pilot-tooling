#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
set -euo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
S=${BALOOT_STATE:-$A/baloot-state}
if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
  # Consumption performs a fresh authoritative pull. A failed pull grants no waiver.
  ${KW_SSH:?central transport required} "python3 '$A/sup/sync_dispatch.py' \"python3 '$A/sup/decision_inventory.py' snapshot '$S'\"" |
    python3 "$A/sup/decision_inventory.py" reconcile "$S"
else
  python3 "$A/sup/decision_inventory.py" snapshot "$S" | python3 "$A/sup/decision_inventory.py" publish "$S"
fi
