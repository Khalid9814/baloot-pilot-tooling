#!/bin/bash
# Existing selftest.sh is the pilot consumer; all enforcement and isolation suites
# run in temporary fixtures without production/GitHub mutation commands.
# PILOT_TEST_TOOLS_ROOT selects the devtools/sknana-tools checkout under test.
# Default: /home/khalid/work/codex-tasks (installed live tools).
# Integration: PILOT_TEST_TOOLS_ROOT=/home/khalid/work/devtools3-wt
set -euo pipefail
export CODEX_TASKS_DEVTOOLS=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
  exec bash "$(dirname "$(readlink -f "$0")")/test-isolated.sh" bash "$0" "$@"
fi
cd "$(dirname "$(readlink -f "$0")")/.."
# The suite contains real child-process wall-clock deadlines. Demoting only
# its processes lets unrelated normal-priority work starve those contracts.
exec python3 -m unittest discover -v -s sup/tests -p 'test_*.py'
