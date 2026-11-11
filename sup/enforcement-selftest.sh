#!/bin/bash
# Existing selftest.sh is the pilot consumer; all enforcement and isolation suites
# run in temporary fixtures without production/GitHub mutation commands.
set -euo pipefail
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
  exec bash "$(dirname "$(readlink -f "$0")")/test-isolated.sh" bash "$0" "$@"
fi
cd "$(dirname "$(readlink -f "$0")")/.."
exec nice -n 15 python3 -m unittest discover -s sup/tests -p 'test_*.py'
