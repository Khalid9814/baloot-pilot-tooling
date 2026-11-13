#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Owner 2026-11-02 ~21:55Z: Aqar may run TWO heavy checks at a time (was one). Two lock slots: .gate.lock (slot 1, the path
# older instructions use) and .gate.lock.2 (slot 2). Usage: heavy.sh <command...>  (waits up to 60 min for a free slot)
A=/home/khalid/work/baloot-autopilot3
deadline=$(( $(date +%s) + ${HEAVY_WAIT_SECONDS:-3600} ))
while :; do
  for l in "$A/.gate.lock" "$A/.gate.lock.2"; do
    exec 7<"$l"
    if flock -n 7; then "$@"; rc=$?; flock -u 7; exec 7>&-; exit $rc; fi
    exec 7>&-
  done
  [ "$(date +%s)" -ge "$deadline" ] && { echo "heavy.sh: no free heavy-check slot after waiting" >&2; exit 75; }
  sleep 5
done
