#!/bin/bash
# One command, one private filesystem, no network/models/services.
set -euo pipefail
export PILOT_TREE=$(readlink -f "${1:?candidate tree required}")
: "${PILOT_TEST_TOOLS_ROOT:?explicit companion root required}"
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
  exec bash "$PILOT_TREE/sup/test-isolated.sh" bash "$PILOT_TREE/sup/tests/e2e/run.sh" "$PILOT_TREE"
fi
exec timeout -k 5 590 python3 "$PILOT_TREE/sup/test-network-filter.py" python3 -B "$PILOT_TREE/sup/tests/e2e/run.py" "$PILOT_TREE"
