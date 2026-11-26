mirror_esc() {
  local p=$1 _mirror_recorded='' _remote_digest=''
  local _mirror_result='' _mirror_delivered=''
  # Deliberate global: select-work.sh reads this incident after mirror_esc returns.
  MIRROR_INCIDENT=''
  if [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
    MIRROR_INCIDENT=$(python3 -B "$D/sup/claim_outcomes/__init__.py" new-incident 2>/dev/null) || MIRROR_INCIDENT=''
    MIRROR_INCIDENT=$(printf '%s' "$MIRROR_INCIDENT" | jq -er . 2>/dev/null) || MIRROR_INCIDENT=''
  fi
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  [[ "$p" =~ ^[1-9][0-9]*$ ]] || return 1
  # Primary evidence travels with its producer identity through the evidence
  # publisher/state sync. Escalation prose must never overwrite that pair.
  if [ -n "$MIRROR_INCIDENT" ]; then
    if python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
      "$MIRROR_INCIDENT" record - pending >/dev/null 2>&1; then
      _mirror_recorded=1
    fi
  fi
  if [ -s "$S/repair-notes-$p.md" ]; then
    $KW_SSH "t=\$(mktemp '$KW_S/.repair-notes-$p.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/repair-notes-$p.md'" < "$S/repair-notes-$p.md" || return 1
  fi
  $KW_SSH "t=\$(mktemp '$KW_S/.ESCALATE-$p.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/ESCALATE-$p'" < "$S/ESCALATE-$p" \
    || { log "PR #$p: could not mirror the escalation to khalidWorks"; return 1; }
  if [ -n "$MIRROR_INCIDENT" ] && [ "$_mirror_recorded" = 1 ]; then
    _remote_digest=$($KW_SSH "sha256sum '$KW_S/ESCALATE-$p' 2>/dev/null | cut -d' ' -f1" \
      2>/dev/null) || _remote_digest=''
    _mirror_result=$(python3 -B "$D/sup/claim_outcomes/__init__.py" mirror-check \
      "$S" "$p" "$MIRROR_INCIDENT" "$_remote_digest" 2>/dev/null) || _mirror_result=''
    _mirror_delivered=$(printf '%s' "$_mirror_result" | python3 -c '
import json
import sys
print("yes" if json.load(sys.stdin).get("delivered") else "no")
' 2>/dev/null) || _mirror_delivered='no'
    if [ "$_mirror_delivered" = yes ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
        "$MIRROR_INCIDENT" record - delivered >/dev/null 2>&1 || true
    fi
  fi
}
