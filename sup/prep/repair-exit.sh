capture_existing_exit() { # Keep unpublished repair custody on every terminal exit.
  [ -n "${FIX_START_HEAD:-}" ] && [ -n "${FIX_REPO:-}" ] || return 0
  [ -z "${TASK_INCIDENT:-}" ] || return 0
  (
    cd "$FIX_REPO" || exit 1
    if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] &&
        git diff --quiet && git diff --cached --quiet &&
        [ -z "$(git ls-files --others --exclude-standard)" ]; then return 0; fi
    task_incident "existing-pr-${fixpr:-unknown}-terminal-exit" "$FIX_START_HEAD"
  )
}
fix_escalate() {
  local kind="$1" detail="$2"
  task_incident "existing-pr-$fixpr-$kind" "${FIX_START_HEAD:-origin/$br}" || {
    log "INFRA: terminal repair capture incomplete; original work retained in $PWD"
  }
  if declare -F nochange_verdict_round > /dev/null; then nochange_verdict_round "$fixpr" "$br" scope; fi
  { echo "# Why PR #$fixpr needs the supervisor ($kind, $(date -u +%FT%TZ))"; printf '%s\n' "$detail"; cat "$S/evidence-$fixpr.md" 2>/dev/null; } > "$S/repair-notes-$fixpr.md.tmp"
  mv "$S/repair-notes-$fixpr.md.tmp" "$S/repair-notes-$fixpr.md"
  task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
  grep -qE "^$fixpr nochange-owner( |$)" "$S/ESCALATE-$fixpr" 2>/dev/null || \
    echo "$fixpr decision-needed $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"
  mirror_esc "$fixpr"
  wake_sup "esc-$fixpr" "PR #$fixpr: $kind. Notes: baloot-state/repair-notes-$fixpr.md"
  log "PR #$fixpr: $kind; escalated (lesson 185)"
}

