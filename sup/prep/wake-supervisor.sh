# Supervisor 2026-11-08 (lesson 37, ESCALATE-1686 and ESCALATE-1659 never woke the supervisor): the wake ran as a background
# subshell followed by `exit 0`, and systemd stops every process of the prep@ unit when its main process exits, so the wake was
# killed before it even stamped. It now runs as its own transient unit (survives the slot), on khalidWorks (sknana goes over KW_SSH).
# The message must not contain single quotes.
wake_sup() { # <dedupe-key> <message> [<pr> <operation> <incident>]
  local k=$1 m=${2//\'/} pr=${3:-} operation=${4:-wake} incident=${5:-$1}
  local receipt= attempt= state=${S:-} schedule_error diagnostic rc wake_command
  if [ -n "$pr" ]; then
    attempt="${EPOCHREALTIME//./}-$$"
    claim_outcome_record "$pr" "$operation" "$incident" - pending "" || return 1
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      state=$KW_S
    fi
    receipt=$(python3 -B - "$D/sup" "$state" "$pr" "$operation" "$incident" "$attempt" <<'WAKE_PATH'
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from claim_outcomes import path_for
print(str(path_for(sys.argv[2],sys.argv[3],sys.argv[4],sys.argv[5]))+'.receipt-'+sys.argv[6])
WAKE_PATH
    ) || return 1
  fi
  local -a receipt_args=()
  [ -z "$receipt" ] || receipt_args=(--receipt "$receipt" --attempt "$attempt")
  schedule_error=$(mktemp "${S:-/tmp}/.wake-error.XXXXXX") || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    wake_command="systemd-run --user --collect --quiet /usr/bin/python3 -B"
    wake_command+=" /home/khalid/work/baloot-autopilot3/sup/run-landed.py"
    wake_command+=" sup/wake-supervisor.sh '$k' '$m (from sknana)' ${receipt_args[*]}"
    if $KW_SSH "$wake_command" > /dev/null 2>"$schedule_error"; then
      rc=0
    else
      rc=$?
    fi
  else
    if systemd-run --user --collect --quiet /usr/bin/python3 -B \
      "$D/sup/run-landed.py" sup/wake-supervisor.sh "$k" "$m" "${receipt_args[@]}" \
      > /dev/null 2>"$schedule_error"; then
      rc=0
    else
      rc=$?
    fi
  fi
  if [ "$rc" != 0 ] && [ -n "$pr" ]; then
    diagnostic=$(tail -c 2048 "$schedule_error")
    claim_outcome_record "$pr" "$operation" "$incident" observation-failure pending "$diagnostic"
  fi
  rm -f "$schedule_error"
  return "$rc"
}
