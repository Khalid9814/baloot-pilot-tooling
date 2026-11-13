#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 119 (owner 2026-11-09: «الطيار بنفسه يشيّك على صفحة حالة GitHub لما يطيح شي، ويعرف إنه عطل خارجي»): the ONE place that asks
# githubstatus.com whether GitHub itself is degraded. Prints "OUTAGE <components...>" (exit 0) when Actions, API Requests, Pull Requests,
# Git Operations or Webhooks is not operational, else "OK" (exit 1). Cached 2 min in baloot-state/gh-status.txt; network errors = unknown
# (prints "UNKNOWN", exit 1: never assume an outage without evidence).
S=/home/khalid/work/baloot-autopilot3/baloot-state; C="$S/gh-status.txt"
if [ -n "$(find "$C" -mmin -2 2>/dev/null)" ]; then cat "$C"; head -1 "$C" | grep -q '^OUTAGE' && exit 0 || exit 1; fi
j=$(curl -s -m 10 https://www.githubstatus.com/api/v2/summary.json) || { echo UNKNOWN; exit 1; }
out=$(printf '%s' "$j" | python3 -B /home/khalid/work/baloot-autopilot3/sup/gh-status.py 2>/dev/null)
[ -n "$out" ] || out=UNKNOWN
printf '%s\n' "$out" > "$C.tmp" && mv "$C.tmp" "$C"
echo "$out"; case "$out" in OUTAGE*) exit 0 ;; *) exit 1 ;; esac
