# After every MAX_FIX failed rounds: the run stops and waits for the supervisor
# (Claude) to answer in $S/guidance.md. The next fix round must follow that guidance. Returns 0 = go fix now.
gate_fix() { # pr, kind(checks|review), evidence-file
  local fixes; fixes=$(cat "$S/fix" 2>/dev/null || echo 0)
  if [ -s "$S/guidance.md" ]; then
    cp "$S/guidance.md" "$W/repo/.autopilot/supervisor-guidance.md"
    mv "$S/guidance.md" "$S/guidance-used-$(date -u +%m%d%H%M).md"; rm -f "$S/ESCALATE"
    log "PR #$1 applying supervisor guidance"; return 0
  fi
  if [ -e "$S/ESCALATE" ]; then log "PR #$1 waiting for supervisor guidance"; return 1; fi
  if [ "$fixes" -gt 0 ] && [ $(( fixes % MAX_FIX )) -eq 0 ] && [ ! -e "$S/guided-$fixes" ]; then
    # No self-diagnosis: the supervisor analyses the raw evidence (CI logs, diff, attempt outputs in $W) independently.
    printf '%s %s %s\n' "$1" "$2" "$W" > "$S/ESCALATE"; touch "$S/guided-$fixes"
    log "PR #$1 escalated to supervisor after $fixes rounds"; tg "🧭 PR #$1 فشل $fixes مرات؛ المشرف يحلل السبب الجذري"
    return 1
  fi
  return 0
}
review_fix() { # uses globals pr, W, fixes; fixes the last review findings
  gate_fix "$pr" review "$W/review.out" || return 0
  echo $((fixes + 1)) > "$S/fix"; cp "$W/review.out" "$W/repo/.autopilot/review-findings.md"
  cd "$W/repo" || return 0
  printf 'Fix every finding in .autopilot/review-findings.md for PR #%s (rules: AGENTS.md). If .autopilot/supervisor-guidance.md exists, follow it first: it is the supervisor root-cause decision. Do not commit.\n' "$pr" > "$W/fix-review.md"
  CODEX_MODEL=$WRITER_MODEL codex_run "$W/repo" "$W/fix-review.md" "$W/fixrev-$fixes.out" workspace-write
  git add -A
  if git -c user.name="Baloot Autopilot (Codex)" -c user.email="200409231+Khalid9814@users.noreply.github.com" commit -q -m "fix: address autopilot review (round $((fixes + 1)))" && git push -q; then
    log "PR #$pr review fix pushed (round $((fixes + 1)))"
  else
    log "PR #$pr review fix round $((fixes + 1)) produced no commit/push"
  fi
}
