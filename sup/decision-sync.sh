#!/bin/bash
set -euo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
S=${BALOOT_STATE:-$A/baloot-state}
if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
  # Consumption performs a fresh authoritative pull. A failed pull grants no waiver.
  ${KW_SSH:?central transport required} "python3 '$A/sup/decision_inventory.py' snapshot '$S'" |
    python3 "$A/sup/decision_inventory.py" reconcile "$S"
else
  python3 "$A/sup/decision_inventory.py" snapshot "$S" | python3 "$A/sup/decision_inventory.py" publish "$S"
fi
