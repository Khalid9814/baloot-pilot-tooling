# No open PR to adopt: implement the next roadmap item as a new draft PR (one slot at a time, so two slots
# never pick the same roadmap item before its PR exists).
if [ -n "$DED" ]; then  # lesson 101: the dedicated slot opens only its own queued slices (WIP cap and focus pause do not apply)
  for _dc in $(ls "$S/dedicated-queue"/*.md 2>/dev/null | sort); do
    packet_branches "$_dc" > /dev/null || continue
    DED_PRIO=$(packet_reserve "$_dc" "$DED") && break
    DED_PRIO=""
  done
  [ -z "$DED_PRIO" ] && { log "dedicated slot $SLOT ($DED): nothing to fix or open now"; exit 0; }
  log "dedicated slot $SLOT ($DED): opening $(head -1 "$DED_PRIO" | cut -c1-100)"
fi
[ -z "$DED" ] && [ "$cap" = 1 ] && exit 0
# deep review 2026-11-08: roadmap claims and the roadmap lock are host-local, so sknana never opens new work; on khalidWorks only the
# queue slot chooses roadmap items, and a fix slot that found nothing to fix may only take a supervisor priority task.
[ "${BALOOT_HOST:-khalidWorks}" = sknana ] && exit 0
# Lesson 137 (2026-11-09: 4 supervisor tasks waited behind slot 6 while fix slots 1-5 idled): an idle fix slot may also release the
# next supervisor priority-queue item (same lock, same gates, atomic mv); it never runs the autonomous roadmap CHOOSE.
[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && ! ls "$S/priority-queue"/*.md > /dev/null 2>&1 && exit 0
# Owner 2026-10-31 (focus mode): while $S/pause-new-prs is fresh (< 6 h) no NEW PR is opened, except queue items named 00-* or 01-* (approved top priorities).

mkdir -p "$S/claims"
exec 7> "$D/.prep-roadmap.lock"
flock -w 600 7 || { log "roadmap choose lock busy"; exit 0; }
# Task claims retire by exact generation/preimage; age never grants release.
# Validate the captured full artifact/view before the context pipeline can hide an error.
_journal_context=$(python3 "${PREP_SOURCE_ROOT:-$D}/sup/prep/journal.py" render "$W" "$JOURNAL_CAPTURE") || bail "supervisor journal context failed verification"
# Codex cannot always read GitHub comments from its sandbox (HTTP 404), so hand it the owner-approved matrix as a file.
{
  echo "# GitHub state $(date -u +%FT%TZ)"
  echo "## Open PRs (other autopilot slots may be working on these; never pick their items)"
  gh pr list -R "$R" --state open --limit 100 --json number,title,headRefName,isDraft,labels --jq '.[] | (.labels | map(.name)) as $l | "#\(.number) [\(.headRefName)] status=\(if ($l | index("autopilot:preparing")) then "ACTIVE (being fixed)" elif ($l | index("autopilot:needs-fix")) then "ACTIVE (needs fix)" else "WAITING for its merge turn (not counted toward the six, but still open: the compatibility matrix and prerequisites apply to it; its item is NOT complete until merged)" end) \(.title)"'
  echo "## Items claimed right now by other autopilot slots (being implemented, no PR yet; never pick these)"
  cat "$S"/claims/* 2>/dev/null
  echo "## Items recently rejected at implementation time (already done, blocked, or not allowed; do not choose again)"
  find "$S" -maxdepth 1 -name skip-items.md -mmin -720 -exec tail -n 40 {} \; 2>/dev/null
  echo "## Captured supervisor journal (diagnostic context; read its availability and limits)"
  printf '%s\n' "$_journal_context"
  echo "## Merged PRs (last 120)"
  gh pr list -R "$R" --state merged --limit 120 --json number,title,headRefName --jq '.[] | "#\(.number) [\(.headRefName)] \(.title)"'
} | iconv -c -f UTF-8 -t UTF-8 > .autopilot/github-state.md  # supervisor 2026-10-25: drop bytes from head -c cuts inside Arabic (broke validators)
# Priority tasks bypass CHOOSE; the original packet is reserved under the common admission lock.
if [ -z "$DED_PRIO" ] && [ ! -s "$S/priority-task.md" ] && [ -d "$S/priority-queue" ]; then
  # Inspect the common admission result, then reserve those exact bytes below.
  qn=""
  for cand in $(ls "$S/priority-queue"/*.md 2>/dev/null | sort); do
    packet_admit "$cand" || continue
    qn=$cand; break
  done
  PRIO_ORIGIN=$qn
fi
[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && [ -z "${PRIO_ORIGIN:-}" ] && exit 0  # lesson 137: fix slots never CHOOSE
PRIO_FILE=""
# Supervisor 2026-11-07 (root fix, A2 taken twice): supervisor priority tasks are claimed only on khalidWorks (one queue, one host).
[ "${BALOOT_HOST:-khalidWorks}" = sknana ] && rm -f "$S/priority-task.md"
if [ -n "$DED_PRIO" ]; then  # lesson 101
  PRIO_FILE=$DED_PRIO
  { head -1 "$PRIO_FILE" | cut -c1-200; echo "supervisor priority task (dedicated slot $SLOT)"; } > .autopilot/chosen-item.txt
  log "taking dedicated priority task: $(head -1 "$PRIO_FILE" | cut -c1-120)"
elif [ -n "${PRIO_ORIGIN:-}" ]; then
  packet_branches "$PRIO_ORIGIN" > /dev/null || exit 0
  PRIO_FILE=$(packet_reserve "$PRIO_ORIGIN" "${DED:-}") || exit 0
  { head -1 "$PRIO_FILE" | cut -c1-200; echo "supervisor priority task (see task instructions)"; } > .autopilot/chosen-item.txt
  log "taking queued supervisor priority task: $(head -1 "$PRIO_FILE" | cut -c1-120)"
elif [ -s "$S/priority-task.md" ]; then
  packet_admit "$S/priority-task.md" "${DED:-}" || { log "direct priority task held by admission"; exit 0; }
  packet_branches "$S/priority-task.md" > /dev/null || exit 0
  PRIO_FILE=$(packet_reserve "$S/priority-task.md" "${DED:-}") || exit 0
  { head -1 "$PRIO_FILE" | cut -c1-200; echo "supervisor priority task (see task instructions)"; } > .autopilot/chosen-item.txt
  log "taking supervisor priority task: $(head -1 "$PRIO_FILE" | cut -c1-120)"
else
  # Roadmap admission is deterministic and fails closed; queue branches above
  # retain their existing packets and never depend on the plan's executability.
  [ -z "$(find "$S/pause-new-prs" -mmin -360 2>/dev/null)" ] || { log "new PRs paused; no autonomous task"; exit 0; }
  rm -f .autopilot/chosen-item.txt .autopilot/task-packet.md .autopilot/NO_TASK.md
  PLAN_NEXT=$(nice -n 15 python3 "$D/sup/plan-next.py" choose --slice-id \
      --plan /home/khalid/work/codex-tasks/master-plan.json --state "$S" \
      --repo "$W/repo" --handoff-dir "$W/repo/.autopilot" 2> "$W/plan-next.err")
  _plan_next_rc=$?
  # Freeze this chooser's report while it owns the roadmap lock. A later
  # chooser may replace the shared report as soon as we release descriptor 7.
  rm -f "$W/plan-next-action.json" || exit 1
  if [ -e "$S/plan-next-action.json" ]; then cp "$S/plan-next-action.json" "$W/plan-next-action.json" || exit 1; fi
  if [ "$_plan_next_rc" = 0 ] &&
      [[ "$PLAN_NEXT" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] && [ "$PLAN_NEXT" != NO_TASK ] &&
      [ -s .autopilot/chosen-item.txt ] && [ -s .autopilot/task-packet.md ] &&
      [ "$(head -1 .autopilot/chosen-item.txt)" = "$PLAN_NEXT" ]; then
    rm -f "$S/choose-notask.key"
    PILOT_TASK_FLOW=prep-roadmap
    log "plan-next admitted $PLAN_NEXT"
  else
    printf 'NO_TASK: deterministic plan admission refused. %s\n' "$(head -c 500 "$W/plan-next.err")" > .autopilot/NO_TASK.md
    touch "$S/choose-notask.key"  # QIDLE: keep the queue slot available for fixes.
    log "no autonomous roadmap task: plan-next returned NO_TASK or failed closed"
    touch "$S/NO_TASK-$SLOT"
    flock -u 7; exec 7>&-
  # Consume this chooser call's durable request list, including earlier requests
  # when a later slice was admitted. Failures remain advisory to prep.
  nice -n 15 python3 "$D/sup/plan_remedy.py" --report "$W/plan-next-action.json" \
    --selection "$PLAN_NEXT" --chooser-rc "$_plan_next_rc" \
    --plan /home/khalid/work/codex-tasks/master-plan.json --state "$S" \
    --repo "$W/repo" || log "plan-next remedy deferred or failed; see slice result in baloot-log.txt"
    exit 0
  fi
fi
if [ -e .autopilot/NO_TASK.md ] || [ ! -s .autopilot/chosen-item.txt ]; then
  log "no autonomous roadmap task: $(head -c 300 .autopilot/NO_TASK.md 2>/dev/null)"; touch "$S/NO_TASK-$SLOT"; exit 0
fi
rm -f "$S/NO_TASK-$SLOT"
# Supervisor 2026-10-29 (root fix): the owner's two-open-A1-slices cap and "never redo merged work" were only prompt
# text, and a slot claimed A1-30 slice 3/3 while #1741/#1750 were open and #1710 had already merged that slice. Enforce both here.
chosen_id=$(head -1 .autopilot/chosen-item.txt | sed 's/^# *//')
a1_id=$(printf '%s' "$chosen_id" | grep -oE '^A1-[0-9]+( slice [0-9]+/[0-9]+)?' || true)
if [ -n "$a1_id" ]; then
  open_a1=$(gh pr list -R "$R" --state open --limit 200 --json title --jq '[.[] | select(.title | test("\\bA1-[0-9]+"))] | length')
  claimed_a1=$(grep -lE ': (# *)?A1-[0-9]+' "$S"/claims/* 2>/dev/null | grep -v "/slot$SLOT\$" | wc -l)
  if [ $((open_a1 + claimed_a1)) -ge "$A1_CAP" ]; then
    [ -n "$PRIO_FILE" ] && [ -s "$PRIO_FILE" ] && queue_publish "$(rq_dir "$PRIO_FILE")/00-cap-wait-$(date -u +%m%d%H%M%S)-s$SLOT.md" < "$PRIO_FILE" && rm -f "$PRIO_FILE"
    log "chosen $a1_id refused by the ${A1_CAP}-open-A1 cap ($open_a1 open A1 PRs + $claimed_a1 A1 claims)${PRIO_FILE:+; priority task returned to the queue}"; touch "$S/NO_TASK-$SLOT"; exit 0
  fi
  if printf '%s' "$a1_id" | grep -q ' slice ' && gh pr list -R "$R" --state merged --limit 300 --json title --jq '.[].title' | grep -qF "$a1_id"; then
    log "chosen $a1_id refused: a merged PR already carries that slice"; touch "$S/NO_TASK-$SLOT"
    [ -n "${PRIO_TAKEN:-}" ] && [ -s "$PRIO_TAKEN" ] && cp "$PRIO_TAKEN" "$S/ESCALATE-notask-$(date -u +%m%d%H%M%S)-s$SLOT"  # deep review: never lose a priority task
    exit 0
  fi
fi
if [ -z "${TASK_LEASE_RECORD:-}" ]; then
  if [ -s "$S/task-lease-slot$SLOT.json" ]; then TASK_LEASE_RECORD=$(cat "$S/task-lease-slot$SLOT.json")
  else TASK_LEASE_RECORD=$(task_lease reserve "${BALOOT_HOST:-khalidWorks}" "$$" < .autopilot/task-packet.md) || exit 1; fi
fi
_task_projection_id=$(task_projection_identity) || exit 1
read -r _task_projection_sid _task_projection_gen <<< "$_task_projection_id"
# Autonomous roadmap reservations have no packet-reservation slot file yet.
# Seed it once from canonical custody before adding the run binding; an existing
# snapshot is validated and left byte-for-byte immutable.
task_lease projection-seed-slot "$_task_projection_sid" "$_task_projection_gen" "$SLOT" >/dev/null || exit 1
TASK_LEASE_RECORD=$(task_lease update "$_task_projection_sid" "$_task_projection_gen" "{\"run\":\"$W\"}") || exit 1
# Keep the registered reservation snapshot immutable. The canonical Task record
# above carries the run binding; the slot projection remains its original
# generation locator until exact retirement.
{ echo "slot $SLOT $(date -u +%FT%TZ): $(head -2 .autopilot/chosen-item.txt | tr '\n' ' ')"; printf 'TASK_CODE: %s\nTASK_CUSTODY: %s\n' "$_task_projection_sid" "$TASK_LEASE_RECORD"; } > "$S/claims/slot$SLOT"
task_projection_register "claims/slot$SLOT" "task-lease-slot$SLOT.json" || exit 1
flock -u 7; exec 7>&-
if [ -n "${_plan_next_rc:-}" ]; then
  # Consume this chooser call's durable request list, including earlier requests
  # when a later slice was admitted. Failures remain advisory to prep.
  nice -n 15 python3 "$D/sup/plan_remedy.py" --report "$W/plan-next-action.json" \
    --selection "$PLAN_NEXT" --chooser-rc "$_plan_next_rc" \
    --plan /home/khalid/work/codex-tasks/master-plan.json --state "$S" \
    --repo "$W/repo" || log "plan-next remedy deferred or failed; see slice result in baloot-log.txt"
fi
