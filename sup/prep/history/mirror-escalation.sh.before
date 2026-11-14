mirror_esc() {
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  local p=$1
  { $KW_SSH "cat > /home/khalid/work/baloot-autopilot3/baloot-state/evidence-$p.md" < "$S/evidence-$p.md" \
    && $KW_SSH "cat > /home/khalid/work/baloot-autopilot3/baloot-state/ESCALATE-$p" < "$S/ESCALATE-$p"; } > /dev/null 2>&1 \
    || log "PR #$p: could not mirror the escalation to khalidWorks"
}
