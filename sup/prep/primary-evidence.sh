# BEGIN primary_evidence_collection
primary_evidence_collection_failed() {
  local reason=$1 rc
  # Another disposition must never be replaced by this collection failure.
  if [ -e "$S/ESCALATE-$fixpr" ] &&
     ! grep -Fqx "$fixpr primary-evidence-collection head=$_evidence_head: $reason" "$S/ESCALATE-$fixpr"; then return 1; fi
  python3 "$D/sup/primary_evidence.py" fail "$S/evidence-$fixpr.md" "$fixpr" "$_evidence_head" "$reason"; rc=$?
  if [ "$rc" = 2 ] && grep -Fq "primary-evidence-collection head=$_evidence_head:" "$S/ESCALATE-$fixpr" 2>/dev/null; then return 1; fi
  [ "$rc" = 0 ] || [ "$rc" = 2 ] || return 1
  printf '%s\n' "$fixpr primary-evidence-collection head=$_evidence_head: $reason" > "$S/ESCALATE-$fixpr"
  python3 "$D/sup/primary_evidence.py" published "$S/evidence-$fixpr.md" "$fixpr" "$_evidence_head" || return 1
  task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
  mirror_esc "$fixpr"
  wake_sup "esc-$fixpr" "PR #$fixpr primary evidence collection failed: $reason"
  log "PR #$fixpr primary evidence collection failed: $reason; escalated without consuming guidance or a fix round"
  return 1
}
primary_evidence_preflight() {
  local accounting
  accounting=$(repair_rpc round-view "$fixpr") || return 1
  if [ "$(python3 -c 'import json,sys;print(int(json.load(sys.stdin)["round_receipt"]["regate_required"]))' <<< "$accounting")" = 1 ]; then
    EVIDENCE_RETIRED=1
    python3 "$D/sup/primary_evidence.py" begin "$S/evidence-$fixpr.md" "$fixpr" "$_evidence_head" || return 1
    return 0
  fi
  local reason run snapshot
  if [ "${EVIDENCE_RETIRED:-0}" != 1 ] &&
     python3 "$D/sup/primary_evidence.py" verify "$S/evidence-$fixpr.md" "$fixpr" "$_evidence_head"; then
    head -1 "$S/evidence-$fixpr.md" | grep -qE '\(checks[:,]' || return 0
    # Enrich a verified private snapshot, never re-seal mutable supervisor prose.
    snapshot=$(mktemp "$S/.primary-evidence-$fixpr.XXXXXX") || {
      primary_evidence_collection_failed 'cannot allocate GitHub evidence snapshot'; return 1;
    }
    if cp "$S/evidence-$fixpr.md" "$snapshot" &&
       cp "$S/evidence-$fixpr.md.identity.json" "$snapshot.identity.json" &&
       python3 "$D/sup/primary_evidence.py" verify "$snapshot" "$fixpr" "$_evidence_head" &&
       run=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["run"])' "$snapshot.identity.json") &&
       nochange_job_evidence "$fixpr" "$snapshot" &&
       python3 "$D/sup/primary_evidence.py" seal "$snapshot" "$fixpr" "$_evidence_head" "$run" &&
       mv "$snapshot" "$S/evidence-$fixpr.md" && mv "$snapshot.identity.json" "$S/evidence-$fixpr.md.identity.json"; then return 0; fi
    rm -f "$snapshot" "$snapshot.identity.json"
  fi
  EVIDENCE_RETIRED=1
  reason=$(python3 "$D/sup/primary_evidence.py" begin "$S/evidence-$fixpr.md" "$fixpr" "$_evidence_head" 2>&1) || {
    primary_evidence_collection_failed "$reason"; return 1;
  }
  log "PR #$fixpr: collecting fresh primary evidence for head $_evidence_head before any repair writer"
}
primary_evidence_regate() {
  local head rc reason
  head=$(git rev-parse HEAD) || { primary_evidence_collection_failed 'cannot read checked-out head'; return 1; }
  [ "$head" = "$_evidence_head" ] || {
    primary_evidence_collection_failed "head moved before collection: expected $_evidence_head, checkout $head"; return 1;
  }
  local_gate; rc=$?
  if [ "$rc" = 0 ]; then
    record_gate_pass || { primary_evidence_collection_failed 'gate passed but pass receipt could not be recorded'; return 1; }
    # A passing collection also needs a bound transcript before review/self-check.
    cp "$W/gate.log" "$S/evidence-$1.md" &&
      python3 "$D/sup/primary_evidence.py" seal "$S/evidence-$1.md" "$1" "$head" "${W##*/}" || {
        primary_evidence_collection_failed 'cannot publish passing gate transcript'; return 1;
      }
    . "${PREP_SOURCE_ROOT:-$D}/sup/primary-evidence.sh"
    mirror_primary_evidence "$1" || { primary_evidence_collection_failed 'cannot mirror passing gate evidence'; return 1; }
  else
    grep -q '^### FAILED:' "$W/gate.log" 2>/dev/null || {
      primary_evidence_collection_failed "local gate rc=$rc without failure transcript (see $W/gate.log)"; return 1;
    }
    gate_failed "$1" || { primary_evidence_collection_failed "gate evidence publication failed (see $W/gate.log)"; return 1; }
    # The existing size-gate escalation is already a terminal disposition.
    [ ! -s "$S/ESCALATE-$1" ] || return 0
  fi
  reason=$(python3 "$D/sup/primary_evidence.py" verify "$S/evidence-$1.md" "$1" "$head" 2>&1) || {
    primary_evidence_collection_failed "collected evidence verification failed: $reason"; return 1;
  }
  python3 "$D/sup/primary_evidence.py" done "$S/evidence-$1.md" "$1" "$head" || {
    primary_evidence_collection_failed 'cannot record collection completion'; return 1;
  }
  repair_credit_regated "$1" "$head" || return 1
  [ "$rc" != 0 ] || mark_prepared "$1"
  return 0
}
# END primary_evidence_collection
