#!/bin/bash
# Local source snapshots; the external Git directory never enters the synced tree.
set -euo pipefail
exec nice -n 15 python3 "$(dirname "$(readlink -f "$0")")/tooling-index.py" "$@"
