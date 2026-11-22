# BEGIN nochange_partBC
nochange_store_signature() {
  local pr=$1 branch=$2 head
  head=$(git rev-parse "origin/$branch") || return 1
  python3 "$D/sup/nochange_preflight.py" signature .autopilot/fix-evidence.md --head "$head" > "$S/nochange-sig-$pr" || return 1
  lifecycle signature "$pr" "$(cat "$S/nochange-sig-$pr")" > /dev/null
}

nochange_record_round() {
  local pr=$1 branch=$2 n
  nochange_store_signature "$pr" "$branch" || return 1
  local row
  row=$(lifecycle nochange "$pr" "$(cat "$S/nochange-sig-$pr")") || return 1
  n=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["count"])' <<< "$row") || return 1

  if [ "$n" -ge 2 ]; then
    # lifecycle nochange committed this exact signature checkpoint atomically.
    repair_checkpoint_project "$pr" "$row" || return 1
    log "ESCALATE $pr nochange-owner"
    lifecycle ask-continue "$pr" > /dev/null || log "PR #$pr: canonical owner continue request deferred"
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
  fi
}

nochange_snapshot_tree() { # Snapshot task bytes without touching the writer's real index.
  local tmp tree rc=1
  tmp=$(mktemp -d /tmp/baloot-repair-tree.XXXXXX) || return 1
  if GIT_INDEX_FILE="$tmp/index" git read-tree HEAD && GIT_INDEX_FILE="$tmp/index" git add -A && \
      tree=$(GIT_INDEX_FILE="$tmp/index" git write-tree); then
    printf '%s\n' "$tree"; rc=0
  fi
  rm -rf "$tmp"; return "$rc"
}

nochange_has_repair() { # Compare pre/post writer bytes, excluding main integration and empty commits.
  local baseline=${REPAIR_TREE:-origin/$2} current
  baseline=$(git rev-parse "$baseline^{tree}") || return 0
  current=$(nochange_snapshot_tree) || return 0
  [ "$current" = "$baseline" ] || return 0
  # The caller separately accounts for a body update acknowledged by GitHub.
  # A local draft body or failed API edit is not a completed repair.
  return 1
}

nochange_verdict_round() { # early terminal verdicts also spent a no-change round
  local pr=$1 branch=$2 class=${3,,}
  class=${class/main_defect/main}
  if ! nochange_has_repair "$pr" "$branch"; then
    log "NOCHANGE class=$class pr=$pr round=$((cnt + 1))"
    nochange_record_round "$pr" "$branch"
  fi
  return 0
}

nochange_main_defect() { # 0 ONLY for complete recognised evidence reproduced on clean origin/main
  local ev=$1 plan kind file rc
  plan=$(python3 "$D/sup/nochange_preflight.py" plan "$ev") || return 1
  [ -n "$plan" ] || return 1
  : > "$W/pin-all-base.tap"
  while read -r kind file; do
    case "$kind" in
      pin)
        timeout 300 node --test --test-reporter=tap "$file" > "$W/pin-head.tap" 2>&1; rc=$?
        [ "$rc" != 0 ] && [ "$rc" != 124 ] && [ "$rc" != 137 ] || return 1
        gate_pinned_on_base origin/main "$file" "$W/pin-head.tap" || return 1
        cat "$W/pin-base.tap" >> "$W/pin-all-base.tap" ;;
      known)
        # Registry recognition is necessary, but stale registry entries alone are never proof.
        python3 "$D/sup/main-known-only.py" "$ev" "$S/main-known-failures.txt" || return 1
        git diff --name-only "$(git merge-base origin/main HEAD)" HEAD | python3 -c 'import json,sys; json.dump(sys.stdin.read().splitlines(),sys.stdout)' > "$W/nochange-changed.json"
        gate_base_run origin/main "$W/known-main-wrapper.log" gate_known_main_run "$W/known-main.log"; rc=$?
        [ "$rc" != 0 ] && [ "$rc" != 124 ] && [ "$rc" != 137 ] && [ "$rc" != 2 ] || return 1
        mkdir -p "$W/main-known-fresh"
        python3 "$D/sup/main-known-auto.py" "$(git rev-parse origin/main)" "$W/main-known-fresh/main-known-failures.auto.txt" "$W/known-main.log" > /dev/null || return 1
        : > "$W/main-known-fresh/main-known-failures.txt"
        python3 "$D/sup/main-known-only.py" "$ev" "$W/main-known-fresh/main-known-failures.txt" || return 1
        cat "$W/known-main.log" >> "$W/pin-all-base.tap" ;;
      *) return 1 ;;
    esac
  done <<< "$plan"
  if grep -qE '^ *not ok [0-9]+ - ' "$ev"; then
    # Evidence includes command headings; compare its complete TAP stream,
    # retaining assertion diagnostics rather than treating a name as proof.
    awk '/^TAP version 13$/ { tap=1 } tap { print } /^# duration_ms / { tap=0 }' "$ev" > "$W/pin-evidence.tap"
    gate_tap_same_failures "$W/pin-evidence.tap" "$W/pin-all-base.tap" || return 1
  fi
  return 0
}

nochange_regate() { # refresh evidence without gate_and_fix's author repair launch
  if [ "${EVIDENCE_RETIRED:-0}" = 1 ]; then primary_evidence_regate "$1"; return $?; fi
  if local_gate; then
    record_gate_pass || return 1
    mark_prepared "$1"
  else
    gate_failed "$1"
  fi
}

nochange_prelaunch() { # copied evidence + repair packet exist; 0 launch, 1 escalated/error, 2 re-gate
  local pr=$1 branch=$2 head sig paths reason="" lifecycle_state
  claim_fence "$pr" || return 1
  lifecycle_state=$(lifecycle state "$pr") || return 1
  head=$(git rev-parse "origin/$branch") || return 1
  if nochange_main_defect .autopilot/fix-evidence.md; then
    { echo "# PR #$pr (checks-infra main-defect)"; cat .autopilot/fix-evidence.md; } > "$S/repair-notes-$pr.md"
    cp "$S/repair-notes-$pr.md" .autopilot/repair-notes.md
    log "NOCHANGE-PREVENTED reason=main-defect pr=$pr"
    echo "$pr main-defect $S/repair-notes-$pr.md" > "$S/ESCALATE-$pr"; mirror_esc "$pr"
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
    return 1
  fi
  sig=$(python3 "$D/sup/nochange_preflight.py" signature .autopilot/fix-evidence.md --head "$head") || return 1
  if python3 "$D/sup/nochange_preflight.py" stale .autopilot/fix-evidence.md --head "$head"; then
    reason=stale-head
  elif [ "$sig" = "$(python3 -c 'import json,sys;print(json.load(sys.stdin)["signature"])' <<< "$lifecycle_state")" ]; then
    reason=same-evidence
  fi
  if [ -n "$reason" ]; then
    # One evidence-only re-gate is enough to determine whether the failure persists.
    # This is separate from model-round accounting: never invent a second writer run.
    if [ "$(python3 -c 'import json,sys;print(json.load(sys.stdin)["regate"])' <<< "$lifecycle_state")" = "$sig" ]; then
      repair_checkpoint "$pr" regate .autopilot/fix-evidence.md || return 1
      if [ "$REPAIR_CHECKPOINT_OUTCOME" != same-authorized-checkpoint ]; then
        lifecycle ask-continue "$pr" > /dev/null || log "PR #$pr: canonical owner continue request deferred"
        gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
        log "PR #$pr: repeated same-evidence re-gate stopped; owner disposition required"
        return 1
      fi
      # Continue through the scope checks below under the existing exact grant.
      # This retry neither repeats the Owner question nor resets repair budgets.
      _infra_only=""
    else
      lifecycle regate "$pr" "$sig" > /dev/null || return 1
      _infra_only=1
      log "NOCHANGE-PREVENTED reason=$reason pr=$pr"
      log "PR #$pr: regate without agent"
      return 2
    fi
  fi
  paths=$(python3 "$D/sup/nochange_preflight.py" scope .autopilot/fix-evidence.md --packet .autopilot/task-packet.md --guidance .autopilot/supervisor-guidance.md) || return 1
  if [ -n "$paths" ]; then
    { echo "# SCOPE_UPDATE_REQUIRED PR #$pr"; printf '%s\n' "$paths"; cat .autopilot/fix-evidence.md; } > "$S/repair-notes-$pr.md"
    echo "$pr SCOPE_UPDATE_REQUIRED $paths" > "$S/ESCALATE-$pr"
    log "NOCHANGE-PREVENTED reason=scope pr=$pr SCOPE_UPDATE_REQUIRED $paths"; mirror_esc "$pr"
    lifecycle ask-scope "$pr" "$paths" > /dev/null || log "PR #$pr: scope owner ask deferred; identical refused request is not retried automatically"
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
    return 1
  fi
}

