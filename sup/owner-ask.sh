#!/usr/bin/env bash
# Supervisor sends exact canonical question bytes; KEY is the durable question id.
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: $0 KEY 'canonical question'" >&2; exit 2; }
D=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$D/sup/owner_telegram.py" ask "$1" "$2"
