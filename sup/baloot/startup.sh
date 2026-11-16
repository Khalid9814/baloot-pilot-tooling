read -r gov_level gov_slots gov_workers < <(python3 "$D/sup/governor_snapshot.py" "$S/load-level")
export VITEST_MAX_WORKERS=${gov_workers:-2}
exec 9> "$D/.baloot.lock"
flock -n 9 || exit 0
[ -e "$S/STOP" ] && { log "stopped (STOP file)"; exit 0; }
paused=$(gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length 2>/dev/null) || paused=unknown  # deep review: owner stop fails closed
[ "$paused" != 0 ] && { log "paused"; exit 0; }
# Count is derived from the durable baseline and eligible physical merge IDs.
# Unknown accounting never grants GOAL/STOP; the scalar is not read as truth.
merged=-1; ACCOUNTING_COUNT_HELD=1
# Lesson 331: detection must alert and continue. Candidate merge gates remain
# enforced even when observation fails; never turn its status into a global stop.
slot_disposition_retry
slot_merge_reconcile
# Bounded core sweep observes terminal task generations even without current.
_close_sweep=$(python3 -B "$D/sup/task_custody.py" close-sweep "$S" /home/khalid/work/baloot-platform) || log "terminal close sweep waits: ${_close_sweep:-unknown}"
_count=$(slot_accounting count "$S") && {
  merged=$(printf '%s\n' "$_count" | jq -er '.count | select(type=="number" and .>=0 and floor==.)') && ACCOUNTING_COUNT_HELD=0
}
[ "$ACCOUNTING_COUNT_HELD" = 0 ] || log "accounting-reconciliation-required: GOAL progress unavailable"
if ! python3 "$D/sup/merge_enforcement.py" observe --state "$S" >> "$D/baloot-log.txt" 2>&1; then
  log "merge_enforcement observe failed (detection only; merge gates still enforced) - CRIT observe-failed"
  printf '%s observe failed; see baloot-log.txt\n' "$(date -u +%FT%TZ)" > "$S/enforcement-observe-failed"
else rm -f "$S/enforcement-observe-failed"; fi

# Agreement production is detection/preparation only (lesson 331).
source "${BALOOT_SOURCE_ROOT:-$D}/sup/agreement-tick.sh" || log "agreement dispatch failed (advisory; tick continues)"
