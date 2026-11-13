#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Hash all admitted bytes. Only a verified central retry envelope is separate.
set -euo pipefail
sup=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [ -f "$sup/packet_retry.py" ]; then
  python3 "$sup/packet_retry.py" original "${BALOOT_STATE:-${sup%/sup}/baloot-state}" "$1" | sha256sum | cut -d' ' -f1
else
  sha256sum "$1" | cut -d' ' -f1
fi
