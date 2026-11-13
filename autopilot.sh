#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# The former issue runner had a separate claim, review and auto-merge lifecycle.
# The canonical timer/service invokes baloot.sh; never start another controller
# from this compatibility entrypoint (including when shadow is explicitly off).
printf '%s\n' 'autopilot.sh is retired; use the canonical baloot.sh service and its task admission workflow.' >&2
exit 0
