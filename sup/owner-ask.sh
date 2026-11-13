#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor sends exact canonical question bytes; KEY is the durable question id.
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: $0 KEY 'canonical question'" >&2; exit 2; }
D=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$D/sup/owner_telegram.py" ask "$1" "$2"
