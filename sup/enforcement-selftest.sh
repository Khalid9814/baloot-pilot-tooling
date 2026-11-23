#!/bin/bash
# Existing selftest.sh is the pilot consumer; all enforcement and isolation suites
# run in temporary fixtures without production/GitHub mutation commands.
# PILOT_TEST_TOOLS_ROOT selects the devtools/sknana-tools checkout under test.
# Companion root is explicit; qualification supplies its frozen generation.
# Integration: PILOT_TEST_TOOLS_ROOT=/home/khalid/work/devtools3-wt
set -euo pipefail
export PILOT_TREE=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
export CODEX_TASKS_DEVTOOLS=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:?explicit companion root required}/devtools}
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
  exec bash "$PILOT_TREE/sup/test-isolated.sh" bash "$PILOT_TREE/sup/enforcement-selftest.sh" "$@"
fi
cd "$PILOT_TREE"
# The suite contains real child-process wall-clock deadlines. Demoting only
# its processes lets unrelated normal-priority work starve those contracts.
if [ -n "${PILOT_TEST_SELECTION_FILE:-}" ]; then
  if [ "$PILOT_TEST_SELECTION_FILE" != "$PILOT_TREE/.pilot-test-selection.json" ]; then
    echo 'enforcement selftest: unexpected selection file path' >&2
    exit 1
  fi
  exec python3 "$PILOT_TREE/sup/ci/run_unittests.py" --selection-file "$PILOT_TEST_SELECTION_FILE"
fi
exec python3 "$PILOT_TREE/sup/ci/run_unittests.py"
