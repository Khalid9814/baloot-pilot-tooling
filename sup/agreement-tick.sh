#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Advisory background production. Never return the producer's status to a tick.
# Close the merge-slot lock in the child; never hold it while models run.
# Lesson 347: every producer run calls plan-next, which pages through the closed-PR history on GitHub; running it
# on every main tick (about once a minute) spent the whole 5000/h API budget and broke every GitHub read of the
# pilot. Agreements are produced ahead of need, so one dispatch per 20 minutes is enough.
_ag_stamp="$S/agreement-producer.last-dispatch"
if [ -n "$(find "$_ag_stamp" -mmin -20 2>/dev/null)" ]; then return 0 2>/dev/null || true; else touch "$_ag_stamp"; fi
if ! (
  exec 9>&-
  nohup bash -c '
    if nice -n 15 python3 "$1/sup/agreement-producer.py" --next 3 --state "$2"; then
      :
    elif [ ! -f "$2/agreement-producer-alert.json" ]; then
      printf '\''{"reason":"agreement producer failed; see agreement-producer.log"}\n'\'' > "$2/agreement-producer-alert.json"
    fi
  ' _ "$D" "$S" >> "$S/agreement-producer.log" 2>&1 < /dev/null &
) 2>/dev/null; then
  printf '%s\n' 'agreement worker dispatch failed (advisory)' >&2
fi
true
