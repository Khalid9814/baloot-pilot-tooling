#!/bin/bash
set -euo pipefail
exec nice -n 15 python3 "$(dirname "$(readlink -f "$0")")/probe-position.py" github-blocked "$@"
