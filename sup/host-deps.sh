#!/bin/bash
# Shared actual worker prerequisites; telemetry only, never a preparation gate.
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
python3 "$(dirname "$(readlink -f "$0")")/host_prerequisites.py" || true
exit 0
