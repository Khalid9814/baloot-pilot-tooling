slot_blocker() { # stage, reason, dependency, judged head, PR, optional detail
  python3 -B "$D/sup/merge_slot.py" blocker --state "$S" --stage "$1" --reason "$2" \
    --dependency "$3" --head "${4:-}" ${5:+--pr "$5"} --detail "${6:-}" || return 1
}
slot_clear_blocker() {
  python3 -B "$D/sup/merge_slot.py" blocker --state "$S" --stage "$1" --status healthy
}

send_back() { # kind, evidence, mandatory judged head; retryable disposition
  local ev="$S/evidence-$pr.md" _ghs hs pending="$S/slot-disposition-$pr" stage draft
  [[ "${3:-}" =~ ^[0-9a-f]{40}$ ]] || { log "PR #$pr send-back refused: missing judged head"; return 2; }
  hs=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null) || { log "PR #$pr send-back deferred: head unreadable"; return 1; }
  if [ "$hs" != "$3" ]; then
    [ ! -d "$pending" ] || mv "$pending" "$pending.stale-$(date +%s)"
    log "PR #$pr head changed since judgment; send-back discarded"; return 0
  fi
  if [ ! -d "$pending" ]; then
    stage=$(mktemp -d "$S/.disposition.XXXXXX") || return 1
    printf '%s\n' "$3" > "$stage/head" && printf '%s\n' "$1" > "$stage/kind" &&
      cp "$2" "$stage/evidence" && mv -T "$stage" "$pending" || { rm -rf "$stage"; return 1; }
  fi
  [ "$(cat "$pending/head")" = "$hs" ] || { log "PR #$pr conflicting disposition intent retained"; return 1; }
  printf '%s disposition pending: %s\n' "$pr" "$pending" > "$S/ESCALATE-disposition-$pr"
  # Preserve the admitted evidence on retries, even if the caller's run is gone.
  stage=$(mktemp "$S/.evidence.XXXXXX") || return 1
  if [ "$1" = checks ] && _ghs=$(bash "$D/sup/gh-status.sh"); then
    { echo "# Why PR #$pr left the merge slot (checks-infra: GitHub outage, $(date -u +%FT%TZ))"; echo "githubstatus.com: $_ghs"; echo "NOT a code failure: make NO code change; the checks re-run after the outage."; cat "$pending/evidence"; } > "$stage"
  else
    { echo "# Why PR #$pr left the merge slot ($1, $(date -u +%FT%TZ))"; cat "$pending/evidence"; } > "$stage"
  fi
  python3 "$D/sup/publication_fence.py" "$S" "$pr" "$3" -- mv -fT "$stage" "$ev" || return 1
  python3 "$D/sup/primary_evidence.py" seal "$ev" "$pr" "$3" "${stage##*/}" || return 1
  draft=$(gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft) || return 1
  if [ "$draft" != true ]; then
    [ "$draft" = false ] && gh pr ready "$pr" -R "$R" --undo >/dev/null 2>&1 || { log "PR #$pr draft transition failed; disposition retained"; return 1; }
  fi
  python3 "$D/sup/publication_fence.py" "$S" "$pr" "$3" -- gh pr edit "$pr" -R "$R" --add-label autopilot:needs-fix >/dev/null || { log "PR #$pr label transition failed; disposition retained"; return 1; }
  # Verify both required remote mutations and the head before retiring custody.
  [ "$(gh pr view "$pr" -R "$R" --json isDraft,headRefOid,labels --jq ".isDraft and .headRefOid == \"$hs\" and ([.labels[].name] | index(\"autopilot:needs-fix\") != null)")" = true ] || return 1
  gh api "repos/$R/actions/runs?head_sha=$hs&event=pull_request&per_page=100" --jq '.workflow_runs[] | select(.status=="in_progress" or .status=="queued" or .status=="waiting" or .status=="pending") | .id' 2>/dev/null |
    while read -r rid; do gh run cancel "$rid" -R "$R" >/dev/null 2>&1; done
  if [ "$(awk '{print $1}' "$S/current" 2>/dev/null)" = "$pr" ]; then slot_owned_retire "$pr" || { log "PR #$pr disposition waits for exact slot ownership"; return 1; }; fi
  rm -rf "$pending"; rm -f "$S/ESCALATE-disposition-$pr"
  log "PR #$pr sent back for fixing ($1); merge slot freed"
}
slot_disposition_retry() { # Recovery is independent of later review/CI gates.
  local pending pr kind head
  for pending in "$S"/slot-disposition-*; do
    [ -d "$pending" ] || continue
    pr=${pending##*/slot-disposition-}; [[ "$pr" =~ ^[1-9][0-9]*$ ]] || continue
    kind=$(cat "$pending/kind") && head=$(cat "$pending/head") || continue
    send_back "$kind" "$pending/evidence" "$head" || log "PR #$pr disposition retry deferred"
  done
  return 0
}
