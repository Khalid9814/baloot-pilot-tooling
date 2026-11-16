cloud_effect() { # Actual publication gets its own inherited run lifetime.
  local kind=$1; shift
  [ "${BALOOT2_SHADOW:-1}" = 0 ] && [ "$REVIEW_CLAIM" = "$n" ] || return 1
  if [ -z "${CLOUD_TASK_RUN:-}" ]; then
    mkdir -p "${S%/baloot-state}/baloot-runs" || return 1
    CLOUD_TASK_RUN=$(mktemp -d "${S%/baloot-state}/baloot-runs/cloud-publish.XXXXXX") || return 1
    resource_lease "$CLOUD_TASK_RUN" owner || return 1
    mkdir "$CLOUD_TASK_RUN/repo" || return 1
  fi
  ( cd "$CLOUD_TASK_RUN/repo" || exit 1
    python3 "${CLOUD_CODE_ORIGIN:-$A}/sup/task-publish.py" --state "$S" --pr "$n" --host khalidWorks --pid $$ --generation "$REVIEW_CLAIM_GENERATION" --kind "$kind" -- "$@"
  )
}
cloud_publish() {
  if [ "$1" = gh ]; then shift; set -- bash -c 'gh "$@"' _ "$@"; fi
  cloud_effect publish python3 "${CLOUD_CODE_ORIGIN:-$A}/sup/lease-publish.py" --state "$S" --pr "$n" --host khalidWorks --pid $$ --generation "$REVIEW_CLAIM_GENERATION" --expected-head "$h" -- "$@"
}
needs_fix() {
  cloud_publish gh pr edit "$1" -R "$R" --remove-label autopilot:prepared --add-label autopilot:needs-fix >/dev/null 2>&1 || return 1
  [ "$(GH_NOCACHE=1 gh api "repos/$R/pulls/$1" --jq '[.labels[].name] | (index("autopilot:needs-fix") != null and index("autopilot:prepared") == null)')" = true ]
}

review_pending_identity() {
  python3 - "$S" "$n" <<'PYPENDING'
import hashlib,json,sys
from pathlib import Path
root=Path(sys.argv[1]);pr=sys.argv[2]
# Guidance keeps its identity when prep consumes it. Duplicate retained copies
# add no new ruling; changed bytes in either location do change the revision.
guidance=sorted({hashlib.sha256(p.read_bytes()).hexdigest() for p in
                 [root/f'guidance-{pr}.md',*root.glob(f'guidance-used-{pr}-*.md')] if p.is_file()})
rows={name:hashlib.sha256((root/name).read_bytes()).hexdigest() if (root/name).is_file() else None
      for name in (f'evidence-{pr}.md',f'required-{pr}.txt')}
rows['guidance']=guidance
print(hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest())
PYPENDING
}
settle_pending_pass() { # Retire only this attempt's unchanged repair disposition.
  local guard="$C/results/$attempt.pending-identity" current
  [ "${phase:-}" = pending ] || return 0
  current=$(review_pending_identity) || return 1
  if [ ! -f "$guard" ] || [ "$(cat "$guard")" != "$current" ]; then
    log "pending PASS #$n retains newer or unowned repair evidence"; return 1
  fi
  # The attempt owns only its separately retained disposition. Never retire an
  # independent evidence file, even if it happened to exist at first collection.
  cmp -s "$C/results/$attempt.pending-evidence.md" "$S/evidence-$n.md" || return 1
  grep -qxF "REVIEW-PENDING: $attempt $h" "$S/evidence-$n.md" || return 1
  current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq ".state == \"open\" and .head.sha == \"$h\" and ([.labels[].name] | all(. != \"autopilot:hold\" and . != \"autopilot:escalated\" and . != \"autopilot:preparing\"))") || return 1
  [ "$current" = true ] || return 1
  cloud_publish gh pr edit "$n" -R "$R" --remove-label autopilot:needs-fix --add-label autopilot:prepared >/dev/null || return 1
  current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq ".head.sha == \"$h\" and ([.labels[].name] | index(\"autopilot:prepared\") != null and index(\"autopilot:needs-fix\") == null)") || return 1
  [ "$current" = true ] && [ "$(review_pending_identity)" = "$(cat "$guard")" ] || return 1
  cloud_publish rm "$S/evidence-$n.md" || return 1
  rm -f "$guard"
}

save_review_evidence() {
  local tmp
  tmp=$(mktemp "$S/.review-evidence.XXXXXX") || return 1
  cat > "$tmp" || { rm -f "$tmp"; return 1; }
  cloud_effect admission python3 "${CLOUD_CODE_ORIGIN:-$A}/sup/review_contract.py" output --state "$S" --pr "$n" --head "$h" --attempt "$attempt" --source-id "$publication_id" --kind evidence --file "$tmp" || { rm -f "$tmp"; return 1; }
  cloud_publish mv -fT "$tmp" "$S/evidence-$n.md" || { rm -f "$tmp"; return 1; }
}

save_review_guidance() {
  local tmp block
  tmp=$(mktemp "$S/.review-guidance.XXXXXX") || return 1
  block=$(mktemp "$C/results/.guidance-block.XXXXXX") || { rm -f "$tmp"; return 1; }
  cat > "$block" || { rm -f "$tmp" "$block"; return 1; }
  cloud_effect admission python3 "${CLOUD_CODE_ORIGIN:-$A}/sup/review_contract.py" output --state "$S" --pr "$n" --head "$h" --attempt "$attempt" --source-id "$publication_id" --kind guidance --file "$block" || { rm -f "$tmp" "$block"; return 1; }
  # Deduplication never bypasses admission: a legacy or subsequently edited
  # draft with this marker must pass the same validator on every retry.
  if grep -qF "## AUTOREVIEW head $h job $t0 cursor $cursor" "$S/guidance-$n.md" 2>/dev/null; then
    cp "$S/guidance-$n.md" "$tmp" || { rm -f "$tmp" "$block"; return 1; }
  else
    { [ ! -e "$S/guidance-$n.md" ] || cat "$S/guidance-$n.md"; } > "$tmp" &&
      cat "$block" >> "$tmp" || { rm -f "$tmp" "$block"; return 1; }
  fi
  if ! cloud_publish bash "$A/sup/publish-guidance.sh" "$n" "$tmp" >> "$LOG" 2>&1; then
    cp "$tmp" "$C/results/${attempt:-legacy}.guidance-rejected.md"
    printf '%s review-guidance-rejected %s\n' "$n" "$C/results/${attempt:-legacy}.guidance-rejected.md" > "$S/ESCALATE-reviewguidance-$n"
    rm -f "$tmp" "$block"; return 1
  fi
  rm -f "$tmp" "$block"
}

