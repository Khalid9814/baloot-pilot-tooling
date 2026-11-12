#!/bin/bash
# Advisory background production. Never return the producer's status to a tick.
# Close the merge-slot lock in the child; never hold it while models run.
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
