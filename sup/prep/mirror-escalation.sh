mirror_outcome() {
  declare -F claim_outcome_record >/dev/null || return 0
  claim_outcome_record "$@"
}

mirror_esc() {
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  local p=$1
  [[ "$p" =~ ^[1-9][0-9]*$ ]] || return 1
  local incident error diagnostic remote
  incident=$(sha256sum "$S/ESCALATE-$p" | cut -d' ' -f1) || return 1
  mirror_outcome "$p" mirror "$incident" - pending "" || return 1
  error=$(mktemp "$S/.mirror-$p.XXXXXX") || return 1
  # Primary evidence travels with its producer identity through the evidence
  # publisher/state sync. Escalation prose must never overwrite that pair.
  if [ -s "$S/repair-notes-$p.md" ]; then
    remote="t=\$(mktemp '$KW_S/.repair-notes-$p.XXXXXX')"
    remote+=" && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/repair-notes-$p.md'"
    if ! $KW_SSH "$remote" < "$S/repair-notes-$p.md" 2>"$error"; then
      diagnostic=$(tail -c 2048 "$error")
      mirror_outcome "$p" mirror "$incident" observation-failure pending "$diagnostic"
      rm -f "$error"
      return 1
    fi
  fi
  remote="t=\$(mktemp '$KW_S/.ESCALATE-$p.XXXXXX')"
  remote+=" && cat > \"\$t\" && mv -fT \"\$t\" '$KW_S/ESCALATE-$p'"
  if ! $KW_SSH "$remote" < "$S/ESCALATE-$p" 2>"$error"; then
    diagnostic=$(tail -c 2048 "$error")
    mirror_outcome "$p" mirror "$incident" observation-failure pending "$diagnostic"
    log "PR #$p: could not mirror the escalation to khalidWorks"
    rm -f "$error"
    return 1
  fi
  rm -f "$error"
  mirror_outcome "$p" mirror "$incident" - delivered "" || return 1
}
