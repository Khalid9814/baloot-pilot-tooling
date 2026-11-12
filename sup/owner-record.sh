#!/usr/bin/env bash
# Both manual and Telegram answers share the locked ledger + chain writer.
# usage: sup/owner-record.sh <KEY> "<question>" "<answer verbatim>"
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 KEY QUESTION ANSWER" >&2; exit 2; }
# Preserve the historical manual-question guillemet normalization.
q=${2//«/\"}; q=${q//»/\"}
D=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$D/sup/owner_record.py" "$1" "$q" "$3"
