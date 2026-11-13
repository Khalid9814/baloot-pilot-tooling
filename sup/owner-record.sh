#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Both manual and Telegram answers share the locked ledger + chain writer.
# usage: sup/owner-record.sh <KEY> "<question>" "<answer verbatim>"
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 KEY QUESTION ANSWER" >&2; exit 2; }
# Preserve the historical manual-question guillemet normalization.
q=${2//«/\"}; q=${q//»/\"}
D=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$D/sup/owner_record.py" "$1" "$q" "$3"
