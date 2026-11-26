# Supervisor 2026-11-08 (lesson 37, ESCALATE-1686 and ESCALATE-1659 never woke the supervisor): the wake ran as a background
# subshell followed by `exit 0`, and systemd stops every process of the prep@ unit when its main process exits, so the wake was
# killed before it even stamped. It now runs as its own transient unit (survives the slot), on khalidWorks (sknana goes over KW_SSH).
# The message must not contain single quotes.
wake_sup() { # <dedupe-key> <message> [pr operation incident]
  local k=$1 m=${2//\'/} pr=${3:-} operation=${4:-} incident=${5:-} row generation attempt receipt delivery
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] && m="$m (from sknana)"
  if [ -n "$incident" ] && [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
    row=$(python3 -B "$D/sup/claim_outcomes/__init__.py" wake-begin \
      "$S" "$pr" "$operation" "$incident" "$k" "$m" 2>/dev/null) || row=''
    if [ -n "$row" ]; then
      row=$(printf '%s' "$row" | python3 -c '
import json
import sys
row = json.load(sys.stdin)
fields = ("generation", "attempt", "delivery")
print("\t".join(str(row[field]) for field in fields))
') || row=''
      IFS=$'\t' read -r generation attempt delivery <<< "$row"
      [ "$delivery" = pending ] || return 0
      if [[ "$generation" =~ ^[0-9a-f]{64}$ && "$attempt" =~ ^[0-9a-f]{32}$ ]]; then
        receipt="$KW_S/wake-receipts/$generation-$attempt.json"
        if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
          $KW_SSH "mkdir -p -- '$KW_S/wake-receipts'" >/dev/null 2>&1 || true
          _notify="systemd-run --user --collect --quiet /usr/bin/python3 -B"
          _notify+=" /home/khalid/work/baloot-autopilot3/sup/run-landed.py"
          _notify+=" sup/wake-supervisor.sh '$k' '$m' --receipt '$receipt' --attempt '$attempt'"
          $KW_SSH "$_notify" > /dev/null 2>&1 || true
        else
          mkdir -p -- "$KW_S/wake-receipts" 2>/dev/null || true
          systemd-run --user --collect --quiet /usr/bin/python3 -B "$D/sup/run-landed.py" \
            sup/wake-supervisor.sh "$k" "$m" --receipt "$receipt" --attempt "$attempt" \
            > /dev/null 2>&1 || true
        fi
        return 0
      fi
    fi
  fi
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    _notify="systemd-run --user --collect --quiet /usr/bin/python3 -B"
    _notify+=" /home/khalid/work/baloot-autopilot3/sup/run-landed.py"
    _notify+=" sup/wake-supervisor.sh '$k' '$m'"
    $KW_SSH "$_notify" > /dev/null 2>&1 || true
  else
    systemd-run --user --collect --quiet /usr/bin/python3 -B "$D/sup/run-landed.py" sup/wake-supervisor.sh "$k" "$m" > /dev/null 2>&1 || true
  fi
}
