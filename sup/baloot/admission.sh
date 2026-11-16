# ---------- merge slot is free: take the next prepared draft (prep.sh workers prepare them in parallel) ----------
[ "${ACCOUNTING_COUNT_HELD:-1}" = 0 ] && [ "$merged" -ge "$GOAL" ] && { touch "$S/STOP"; exit 0; }
next=""
# Keep main health separate from merge ordering. Unknown observation cannot
# clear an existing red alert; priority repair PRs retain their recovery lane.
prio=""
_health=$(python3 "$D/sup/main_health.py") || _health='{"state":"unknown"}'
_main_health=$(printf '%s\n' "$_health" | jq -r '.state // "unknown"')
mainsha=$(printf '%s\n' "$_health" | jq -r '.head // ""')
mainred=$(printf '%s\n' "$_health" | jq -r '.red // [] | join(", ")')
_nightred=$(python3 -B "$D/sup/merge_slot.py" scheduled --state "$S" --health-json "$_health") || { log "scheduled health classification unreadable"; _nightred=$(printf '%s\n' "$_health" | jq -r '.scheduled // [] | join(", ")'); }
if [ -n "$_nightred" ]; then
  printf 'scheduled run red on main %s: %s (detection only, lesson 136)\n' "$mainsha" "$_nightred" > "$S/ESCALATE-nightly-${mainsha:0:8}"
fi
case "$_main_health" in
  red) printf 'main %s red: %s\n' "$mainsha" "$mainred" > "$S/ESCALATE-mainred" ;;
  green) rm -f "$S/ESCALATE-mainred" ;;
  *) _main_health=unknown; log "main health unreadable; only priority repair candidates eligible" ;;
esac
_ordered=$(python3 "$D/sup/merge_slot.py" order --state "$S") || { log "merge ordering unreadable; slot waits"; exit 0; }
_owner_next=$(cat "$S/owner-merge-priority" 2>/dev/null); [ -z "$_owner_next" ] || prio=$_owner_next
for cand in $_ordered; do
  csha=$(gh pr view "$cand" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
  [[ "$csha" =~ ^[0-9a-f]{40}$ ]] || { slot_blocker "admission-$cand" head-observation-failed GitHub-head "" "$cand"; continue; }
  # Ordering (including owner next) cannot override the main-health predicate.
  python3 "$D/sup/main_health.py" --health "$_main_health" --allow-pr "$cand" || { slot_blocker "admission-$cand" main-health-refused main-health "$csha" "$cand" "$_health"; continue; }
  # autopilot:hold = owner approval required before merge (e.g. workflow/governance changes): never auto-merged.
  gh pr view "$cand" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:prepared") != null) and (index("autopilot:preparing") == null) and (index("autopilot:needs-fix") == null) and (index("autopilot:hold") == null) and (index("autopilot:escalated") == null)' | grep -q true || { slot_blocker "admission-$cand" labels-refused GitHub-labels "$csha" "$cand"; continue; }
  # Main moved since it was prepared: the slot merges main itself below (generated-file conflicts are regenerated).
  # Fresh bot findings return to repair before slot admission. Protected diffs
  # wait for exact-head owner approval before occupying the merge slot.
  if [ ! -s "$S/owner-approved-github-$cand" ] && gh pr view "$cand" -R "$R" --json files --jq '[.files[].path] | any(startswith(".github/"))' 2>/dev/null | grep -q true; then
    [ -e "$S/ghwait-$cand" ] || { touch "$S/ghwait-$cand"; log "PR #$cand waits for the owner approval of its .github diff before the merge slot (lesson 152)"; }
    slot_blocker "admission-$cand" owner-approval-wait owner "$csha" "$cand"
    continue
  fi
  # Auto-review PASS must cover this exact head or the verified net diff.
  if [ ! -e "$D/autoreview/PAUSE" ] && [ -n "$csha" ] && ! bash "$D/sup/review.sh" "$cand" --check > /dev/null 2>&1; then
    [ -e "$S/arwait-$cand-$csha" ] || { touch "$S/arwait-$cand-$csha"; log "PR #$cand waits for the auto-review PASS on ${csha:0:8} before the merge slot"; }
    slot_blocker "admission-$cand" review-pass-wait autoreview "$csha" "$cand"
    continue
  fi
  if [ -n "$csha" ] && [ "$(bot_state "$cand" "$csha")" = findings ]; then
    slot_findings_inventory "$cand" "$csha" "$S/findings-$cand-$csha.json" || { log "PR #$cand: findings unreadable; retained in queue"; continue; }
    cfresh=$(jq length "$S/findings-$cand-$csha.json")
    if [ "${cfresh:-0}" -gt 0 ] && ! bash "$D/sup/p2defer.sh" "$cand" "$csha" >> "$D/sup/p2defer.log" 2>&1; then
      { echo "# Why PR #$cand left the queue (early bot review, $(date -u +%FT%TZ))"
        echo "The Codex bot reported findings on head $csha while the PR waited for the merge slot. Fix them; the review threads hold the details."
        echo; echo "## Findings on ${csha:0:8} (verbatim)"
        slot_findings_evidence "$cand" "$csha" "$S/findings-$cand-$csha.json"
      } > "$S/findings-$cand-$csha.md"
      # Use the same sealed, head-bound retryable disposition as the slot.
      pr=$cand
      send_back review "$S/findings-$cand-$csha.md" "$csha" || { slot_blocker "admission-$cand" disposition-pending needs-fix "$csha" "$cand"; continue; }
      slot_clear_blocker "admission-$cand" || exit 1
      continue
    fi
  fi
  python3 "$D/sup/merge_enforcement.py" candidate --pr "$cand" --state "$S" >> "$D/baloot-log.txt" 2>&1 || { slot_blocker "admission-$cand" candidate-enforcement-refused enforcement "$csha" "$cand"; continue; }
  slot_clear_blocker "admission-$cand" || exit 1
  next=$cand; break
done
[ -z "$next" ] && { log "merge slot idle; waiting for a prepared PR"; exit 0; }
