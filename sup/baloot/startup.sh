read -r gov_level gov_slots gov_workers < <(python3 "$D/sup/governor_snapshot.py" "$S/load-level")
export VITEST_MAX_WORKERS=${gov_workers:-2}
exec 9> "$D/.baloot.lock"
flock -n 9 || exit 0
[ -e "$S/STOP" ] && { log "stopped (STOP file)"; exit 0; }
paused=$(gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length 2>/dev/null) || paused=unknown  # deep review: owner stop fails closed
[ "$paused" != 0 ] && { log "paused"; exit 0; }
merged=$(cat "$S/merged" 2>/dev/null || echo 0)
# Lesson 331: detection must alert and continue. Candidate merge gates remain
# enforced even when observation fails; never turn its status into a global stop.
slot_disposition_retry
slot_merge_reconcile
if ! python3 "$D/sup/merge_enforcement.py" observe --state "$S" >> "$D/baloot-log.txt" 2>&1; then
  log "merge_enforcement observe failed (detection only; merge gates still enforced) - CRIT observe-failed"
  printf '%s observe failed; see baloot-log.txt\n' "$(date -u +%FT%TZ)" > "$S/enforcement-observe-failed"
else rm -f "$S/enforcement-observe-failed"; fi

# Agreement production is detection/preparation only (lesson 331).
source "${BALOOT_SOURCE_ROOT:-$D}/sup/agreement-tick.sh" || log "agreement dispatch failed (advisory; tick continues)"
