#!/bin/bash
# Qualification and activation are one operation. No services need to be running.
set -euo pipefail
unset GIT_DIR GIT_WORK_TREE
exec python3 -B "$(dirname "$(readlink -f "$0")")/landing.py" "$@"
