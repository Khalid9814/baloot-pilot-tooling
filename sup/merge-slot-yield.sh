#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Sourced by the slot: return the current PR to prepared before an owner-approved
# head takes precedence. Unknown input keeps the slot idle, never authorizes merge.
merge_slot_yield() {
  local rc=0
  python3 "$D/sup/merge_slot.py" guard --state "$S" --pr "$pr" || rc=$?
  if [ "$rc" = 13 ]; then log "merge slot paused for the owner request (12h maximum)"; return 1; fi
  if [ "$rc" = 12 ]; then
    gh pr edit "$pr" -R "$R" --add-label autopilot:prepared >/dev/null || return 1
    slot_owned_retire "$pr" || { log "PR #$pr yield waits for exact slot ownership"; return 1; }
    log "PR #$pr yielded to the exact-head owner-approved next merge"
    return 1
  fi
  return "$rc"
}
