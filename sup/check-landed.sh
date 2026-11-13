#!/bin/bash
set -euo pipefail
exec python3 "$(dirname "$(readlink -f "$0")")/landing.py" --check-live "${1:?tooling worktree required}"
