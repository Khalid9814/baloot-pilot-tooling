#!/bin/bash
# No model or network calls; runs every fixture using production bwrap + strace.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
export PILOT_REAL_ISOLATION=1
exec nice -n 15 python3 -m unittest -v sup/tests/test_pilot_flows.py sup/tests/test_position_launcher.py
