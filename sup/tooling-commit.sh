#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Local source snapshots; the external Git directory never enters the synced tree.
set -euo pipefail
exec nice -n 15 python3 "$(dirname "$(readlink -f "$0")")/tooling-index.py" "$@"
