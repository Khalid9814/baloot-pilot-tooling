mirror_esc() {
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  local p=$1
  [[ "$p" =~ ^[1-9][0-9]*$ ]] || return 1
  # Primary evidence travels with its producer identity through the evidence
  # publisher/state sync. Escalation prose must never overwrite that pair.
  if [ -s "$S/repair-notes-$p.md" ]; then
    $KW_SSH "t=\$(mktemp '$KW_S/.repair-notes-$p.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/repair-notes-$p.md'" < "$S/repair-notes-$p.md" || return 1
  fi
  $KW_SSH "t=\$(mktemp '$KW_S/.ESCALATE-$p.XXXXXX') && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/ESCALATE-$p'" < "$S/ESCALATE-$p" \
    || { log "PR #$p: could not mirror the escalation to khalidWorks"; return 1; }
}
