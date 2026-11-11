#!/bin/bash
# Sourced by the slot: return the current PR to prepared before an owner-approved
# head takes precedence. Unknown input keeps the slot idle, never authorizes merge.
merge_slot_yield() {
  local rc=0
  python3 "$D/sup/merge_slot.py" guard --state "$S" --pr "$pr" || rc=$?
  if [ "$rc" = 13 ]; then log "merge slot paused for the owner request (12h maximum)"; return 1; fi
  if [ "$rc" = 12 ]; then
    gh pr edit "$pr" -R "$R" --add-label autopilot:prepared >/dev/null || return 1
    rm -f "$S/current" "$S/reviewed" "$S/fix"
    log "PR #$pr yielded to the exact-head owner-approved next merge"
    return 1
  fi
  return "$rc"
}
