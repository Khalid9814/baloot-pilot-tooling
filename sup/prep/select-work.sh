trap '_repair_exit=$?; capture_existing_exit; repair_round_complete "$_repair_exit"; [ -z "${TASK_START_HEAD:-}" ] || [ -n "${newpr:-}${INITIAL_JOB:-}" ] || task_incident task-exited-without-pr "$TASK_START_HEAD"; task_release; pg_stop; rm -f "$S/claims/slot$SLOT" ${fixpr:+"$S/working-$fixpr"} ${adopt:+"$S/working-$adopt"} ${newpr:+"$S/working-$newpr"}; release_pr "${fixpr:-}"; release_pr "${adopt:-}"; release_pr "${_initial_disposition_pr:-}"' EXIT
# Highest priority: PRs sent back from the merge slot (failed checks/review/conflicts), unless escalated.
fixpr=""; adopt=""; WRITER_RECOVERY=""; _infra_only=""; SELFTRIAGE=""
# it only takes the supervisor priority queue (or chooses a roadmap item) and opens NEW PRs. Other slots fix.
QUEUE_SLOT=${BALOOT_QUEUE_SLOT:-6}
# The queue slot supplies fixing capacity whenever no admitted packet can run.
QIDLE=0
# QIDLE depends on the same receipt, scope, dedication and prerequisite checks as dispatch.
_qrunnable=0
if [ "$SLOT" = "$QUEUE_SLOT" ]; then
  _qprobe=$(mktemp -d /tmp/baloot-routing.XXXXXX) || _qprobe=""
  for _qc in "$S/priority-task.md" "$S/priority-queue"/*.md; do
    [ -n "$_qprobe" ] && [ -s "$_qc" ] && cp "$_qc" "$_qprobe/${_qc##*/}" || continue
    if packet_admit "$_qprobe/${_qc##*/}"; then _qrunnable=1; break; fi
  done
  [ -z "$_qprobe" ] || rm -rf "$_qprobe"
  [ "$_qrunnable" != 0 ] || QIDLE=1
fi
# deep review 2026-11-08: fix slots always fix first (a waiting priority task no longer makes them skip needs-fix PRs); the queue
# slot fixes only in QIDLE. Opening NEW work is limited below (queue slot, or a priority task when a fix slot found nothing).
if [ "$SLOT" != "$QUEUE_SLOT" ] || [ "$QIDLE" = 1 ]; then
fixpr=""
# Owner 2026-10-30: his top-priority PRs (e.g. the TestFlight setup) must not wait behind older PRs. $S/prep-first.txt lists PR numbers (one per line) to fix FIRST; the rest keep PR-number order.
FIRST=$(cat "$S/prep-first.txt" 2>/dev/null | tr -cs '0-9' ' ')
# Ported from Aqar (owner 2026-11-07 «الأولوية للسلاسل المترابطة»): in every dependent stack of devtools/overlap-stacks.json the
# first still-open PR blocks the rest, so it gets autopilot:first (prep, merge slot and reviewers already honour that label).
for _hp in $(python3 -c 'import json,sys
for st in json.load(open("/home/khalid/work/codex-tasks/devtools/overlap-stacks.json")).get("stacks", []):
    print(" ".join(str(n) for n in st.get("prs", [])))' 2>/dev/null | while read -r _stack; do
      for _n in $_stack; do
        _st=$(gh pr view "$_n" -R "$R" --json state --jq .state 2>/dev/null)
        [ "$_st" = OPEN ] && { echo "$_n"; break; }
      done
    done | sort -u); do
  gh pr view "$_hp" -R "$R" --json labels --jq '[.labels[].name] | index("autopilot:first") != null' 2>/dev/null | grep -q true \
    || { gh pr edit "$_hp" -R "$R" --add-label autopilot:first > /dev/null 2>&1 && log "PR #$_hp heads a dependent stack: labelled autopilot:first"; }
done
# Owner 2026-11-04 06:20Z: PRs labelled autopilot:first are fixed before other needs-fix PRs (CI cost plan).
# Lesson 36 (fair order): autopilot:first first, then the longest-waiting PR (oldest central last-claim stamp); see sup/fair-order.sh.
CANDS=$(gh pr list -R "$R" --state open --limit 200 --label autopilot:needs-fix --json number,labels --jq '.[] | "\(.number) \(if ((.labels | map(.name) | index("autopilot:first")) == null) then 0 else 1 end)"' | S="$S" bash "$D/sup/fair-order.sh")
ORDERED=""
for f in $FIRST; do case " $CANDS " in *" $f "*) ORDERED="$ORDERED $f" ;; esac; done
for c in $CANDS; do case " $FIRST " in *" $c "*) ;; *) ORDERED="$ORDERED $c" ;; esac; done
# Owner 2026-10-31 (focus mode, "اعتمد"): $S/focus-only.txt lists the PRs that get ALL the fix capacity (WIP cap ~4). If none of them is waiting for a fix, the filter is ignored,
# so slots never idle forever. Remove the file to leave focus mode.
if [ -s "$S/focus-only.txt" ]; then
  FOC=$(tr -cs '0-9' ' ' < "$S/focus-only.txt"); NEWORD=""
  for c in $ORDERED; do case " $FOC " in *" $c "*) NEWORD="$NEWORD $c" ;; esac; done
  [ -n "$NEWORD" ] && ORDERED=$NEWORD
fi
if [ -n "$DEDALL" ]; then  # lesson 101
  _dord=""
  # lesson 176: one list call for all titles instead of one "gh pr view" per candidate per tick
  _titles=$(gh pr list -R "$R" --state open --limit 200 --json number,title --jq '.[] | "\(.number)\t\(.title)"' 2>/dev/null)
  for c in $ORDERED; do
    _t=$(printf '%s\n' "$_titles" | awk -F'\t' -v p="$c" '$1==p {print $2}'); _m=0
    for _d in $DEDALL; do case "$_t" in *"($_d"*) _m=1 ;; esac; done
    if [ -n "$DED" ]; then case "$_t" in *"($DED"*) _dord="$_dord $c" ;; esac
    elif [ "$_m" = 0 ]; then _dord="$_dord $c"; fi
  done
  ORDERED=$_dord
fi
# Defer heavy work only when every configured local gate lock is busy and the remote host has observed capacity.
if [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] && [ -n "$ORDERED" ]; then
  _busy=0; _complete=1; _capacity=1; _locks=("$D/.gate.lock")
  if [ "${BALOOT_HEAVY_LOCKS:-1}" -ge 2 ] 2>/dev/null; then _locks+=("$D/.gate.lock.2"); _capacity=2; fi
  for _l in "${_locks[@]}"; do
    flock -n -E 75 "$_l" true 2>/dev/null; _lrc=$?
    case "$_lrc" in 0) ;; 75) _busy=$((_busy + 1)) ;; *) _complete=0 ;; esac
  done
  _skw=$(find "$S/sknana-working.txt" -mmin -3 2>/dev/null | head -1)
  _skn=99; [ -n "$_skw" ] && _skn=$(grep -c '^[0-9]' "$S/sknana-working.txt" 2>/dev/null); _skn=${_skn:-99}  # deep review: no "0\n99"
  # A stale remote capacity observation uses the existing conservative two-slot fallback.
  _sks=$(grep -o 'governor\] load level [a-z]* -> [a-z]* (slots [0-9]*' "$S/sknana-log.txt" 2>/dev/null | tail -n 1 | grep -o '[0-9]*$')
  [ -n "$(find "$S/sknana-log.txt" -mmin -10 2>/dev/null)" ] || _sks=2
  _sks=${_sks:-2}; [ "$_sks" -gt 4 ] && _sks=4
  [ -e "$S/sknana-draining" ] && _skw=""
  if [ "$_complete" = 1 ] && [ "$_busy" = "$_capacity" ] && [ -n "$_skw" ] && [ "${_skn:-99}" -lt "$_sks" ]; then
    _keep=""
    for c in $ORDERED; do [ -e "$S/github-ci-only-$c" ] && _keep="$_keep $c"; done
    log "heavy-check slots busy on khalidWorks; leaving heavy-gate PRs to sknana ($_skn working of $_sks allowed there)${_keep:+; still eligible here (light gate):$_keep}"
    ORDERED=$_keep
  fi
fi
# Recovery candidates still take the normal cross-host claim and fresh label checks.
WRITER_RECOVERY=${WRITER_RECOVERY:-}
if ! declare -F select_claim_candidate >/dev/null; then
  select_claim_candidate() {
    claim_pr "$1" && fixpr=$1
  }
fi
_writer_recoveries=$(writer_verification_candidates)
for _rp in $(printf '%s\n' "$_writer_recoveries" | awk '{print $1}'); do
  case " $ORDERED " in *" $_rp "*) ;; *) ORDERED="$ORDERED $_rp" ;; esac
done
_reconcile_pending_wakes() {
  if declare -F KW_SSH >/dev/null; then
    KW_SSH=KW_SSH
  fi
  _wake_json=$(python3 -B "$D/sup/claim_outcomes/__init__.py" pending-wakes \
    "$S" 2>/dev/null) || return 0
  _wake_rows=$(printf '%s' "$_wake_json" | python3 -c '
import json
import sys
fields = ("pr", "incident", "identity", "wake_attempt", "wake_key", "wake_message_sha256")
for row in json.load(sys.stdin):
    print("\t".join(str(row.get(field, "")) for field in fields))
') || return 0
  _wake_count=0
  while IFS=$'\t' read -r _pr _incident _generation _attempt _key _digest; do
    [ -n "$_pr" ] || continue
    _wake_count=$((_wake_count + 1))
    [ "$_wake_count" -le 10 ] || break
    _receipt="$KW_S/wake-receipts/$_generation-$_attempt.json"
    if declare -F KW_SSH >/dev/null; then
      _raw=$($KW_SSH "cat -- '$_receipt'" 2>/dev/null) || _raw=''
    else
      _raw=$(timeout 20 $KW_SSH "cat -- '$_receipt'" 2>/dev/null) || _raw=''
    fi
    _receipt_result=$(printf '%s' "$_raw" | python3 -B "$D/sup/claim_outcomes/__init__.py" \
      wake-check --stdin "$_generation" "$_attempt" "$_key" "$_digest" 2>/dev/null) || _receipt_result=''
    _receipt_status=$(printf '%s' "$_receipt_result" | python3 -c '
import json
import sys
row = json.load(sys.stdin)
print(row.get("status", "") if row.get("valid") else "")
' 2>/dev/null) || _receipt_status=''
    if [ "$_receipt_status" = success ]; then
        python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$_pr" wake "$_incident" \
          record - delivered >/dev/null 2>&1 || true
    elif [ "$_receipt_status" = failure ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$_pr" wake "$_incident" \
        record - reconciled 'wake receipt failure' >/dev/null 2>&1 || true
    else
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$_pr" wake \
        "$_incident" record - pending >/dev/null 2>&1 || true
    fi
  done <<< "$_wake_rows"
}
if [ "${BALOOT_HOST:-khalidWorks}" = sknana ] && \
  [ -f "$D/sup/claim_outcomes/__init__.py" ] && [ -f "$S/claim-outcomes.sqlite3" ]; then
  export D S KW_S BALOOT_HOST KW_SSH
  export -f _reconcile_pending_wakes
  if declare -F KW_SSH >/dev/null; then
    export -f KW_SSH
  fi
  timeout 30 bash -c _reconcile_pending_wakes >/dev/null 2>&1 || true
fi
for cand in $ORDERED; do
  _recovery=$(printf '%s\n' "$_writer_recoveries" | awk -v pr="$cand" '$1==pr {print $2; exit}')
  # gh pr list --label uses the search index, which lags; confirm the labels directly before claiming.
  # deep review 2026-11-08: claim inside the loop, so a PR held by another slot/host does not waste this round
  _labels=$(GH_NOCACHE=1 gh pr view "$cand" -R "$R" --json labels --jq '[.labels[].name]') || continue
  python3 - "$_labels" "$_recovery" <<'RECOVERY_LABELS' || continue
import json,sys
labels=json.loads(sys.argv[1])
sys.exit(0 if ('autopilot:needs-fix' in labels and 'autopilot:preparing' not in labels
               and 'autopilot:hold' not in labels
               and ('autopilot:escalated' not in labels or sys.argv[2])) else 1)
RECOVERY_LABELS
  # Lesson 204: a blocked pre-review waits for the rest of its review batch (cloud auto-review + Codex bot, same head, max 40 min).
  rb_waiting "$cand" && continue
  if select_claim_candidate "$cand"; then
    WRITER_RECOVERY=$_recovery
    # Polish fix 4 (lesson 187; lessons 171/183 were partial): on sknana, the PR's state files are pulled from khalidWorks right after
    # the claim, so a round never starts from state older than the authoritative host's (evidence, guidance, counters).
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      if ! refresh_claim_state "$cand"; then
        log "PR #$cand: authoritative refresh failed; releasing without a writer"
        release_pr "$cand"; fixpr=""; continue
      fi
      if [ -s "$S/ESCALATE-$cand" ] && { [ -z "$_recovery" ] ||
          { [ "$(cat "$S/ESCALATE-$cand")" != "$cand decision-needed $S/evidence-$cand.md" ] && [ "$(cat "$S/ESCALATE-$cand")" != "$cand decision-needed $S/repair-notes-$cand.md" ]; }; }; then
        release_pr "$cand"; fixpr=""; WRITER_RECOVERY=""; continue
      fi
      log "PR #$cand: state files refreshed from khalidWorks after the claim (lesson 187)"
    fi
    break
  else
    _claim_status=$?
    if [ "$_claim_status" = 75 ]; then
      claim_selection_stop=1
      break
    fi
  fi
done
[ "${claim_selection_stop:-0}" = 1 ] && exit 0
[ -n "$fixpr" ] && { echo $$ > "$S/working-$fixpr"; gh pr edit "$fixpr" -R "$R" --add-label autopilot:preparing > /dev/null; }
# Lesson 204: a pending review batch becomes ONE evidence file (pre-review, Luna, cloud auto-review, Codex bot threads) for this round.
[ -n "$fixpr" ] && rb_combine "$fixpr"
if [ -n "$fixpr" ] && [ -z "${WRITER_RECOVERY:-}" ] && [ ! -s "$S/pending-squash-$fixpr.json" ] && ! resource_evidence_leases "$S/evidence-$fixpr.md" "$D/baloot-runs"; then
  log "PR #$fixpr evidence run retired; collecting fresh gate evidence before any repair writer"
  EVIDENCE_RETIRED=1
fi
if [ -n "$fixpr" ] && [ -z "${WRITER_RECOVERY:-}" ] && [ ! -s "$S/pending-squash-$fixpr.json" ]; then
  _evidence_head=$(GH_NOCACHE=1 gh pr view "$fixpr" -R "$R" --json headRefOid --jq .headRefOid) || exit 0
  primary_evidence_preflight || exit 0
fi
# light-gate-sync remains the existing decision writer; publication revalidates current authority.
bash "$D/sup/light-gate-sync.sh"
# Supervisor 2026-11-08 (deep review): decide escalation right after the claim, BEFORE the expensive clone/npm/PostgreSQL setup.
if [ -n "$fixpr" ] && [ -z "${WRITER_RECOVERY:-}" ] && [ "${EVIDENCE_RETIRED:-0}" != 1 ]; then
  cnt=$(repair_count_current "$fixpr") || { log "PR #$fixpr: central accounting unavailable or adoption required"; exit 0; }
  _gfresh=$(find "$S" -maxdepth 1 \( -name "guidance-$fixpr.md" -o -name "guidance-used-$fixpr-*.md" \) -mmin -180 2>/dev/null | head -1)
  # Lesson 49 (ESCALATE-1647 at 17:15: evidence "3 passed, 0 failed, 1 infrastructure"): an infrastructure-only result is not a
  # PR defect and never escalates, whatever header wrote it (old rounds wrote "(checks:" for a timeout).
  _infra_only=""
  if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks-infra' || \
     grep -qE '^# Local CI gate summary: [0-9]+ passed, 0 failed, [1-9][0-9]* infrastructure' "$S/evidence-$fixpr.md" 2>/dev/null; then _infra_only=1; fi
  # Lesson 147 (#1694: a controlled same-head rerun of the failing GitHub run PASSED, but the PR kept "checks" evidence from attempt 1 and
  # spent fix rounds 3-4 on a failure that no longer existed): when every GitHub run named in "checks" evidence now concludes success,
  # the evidence is superseded -> re-gate without Codex (the merge gate then judges the current CI state).
  if [ -z "$_infra_only" ] && head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks,'; then
    _runs=$(grep -oE 'actions/runs/[0-9]+' "$S/evidence-$fixpr.md" | sort -u | sed 's|actions/runs/||')
    if [ -n "$_runs" ]; then
      _allok=1; for _r in $_runs; do [ "$(gh run view "$_r" -R "$R" --json conclusion --jq .conclusion 2>/dev/null)" = success ] || { _allok=0; break; }; done
      [ "$_allok" = 1 ] && { _infra_only=1; log "PR #$fixpr: the GitHub runs in its evidence now pass (controlled rerun); evidence superseded, re-gating without Codex (lesson 147)"; }
    fi
  fi
  # Lesson 55 (#1681 at 19:01Z: infra-only evidence skipped the agent although an owner-approved scope guidance was waiting):
  # supervisor guidance not yet consumed by a round is work to do, so the agent runs.
  # Guidance consumption follows the centrally reserved content digest, never
  # the local projection's write/replication time. It cannot extend the ceiling.
  if [ -n "$_infra_only" ]; then
    _guidance_pending=$(repair_guidance_pending "$fixpr") || exit 0
    if [ "$_guidance_pending" = 1 ]; then
      _infra_only=""; log "PR #$fixpr: infrastructure-only evidence, but new central guidance content is waiting; the agent runs"
    fi
  fi
  # Lesson 115 (owner closed #1681 after 32 rounds / 2 days): fresh supervisor guidance kept resetting the round-3 escalation, so a PR
  # could cycle without limit. HARD OWNER CHECKPOINT: every 10 fix rounds the PR stops and asks the owner (continue / split / stop),
  # whatever guidance exists. baloot-state/owner-continue-<pr> (written only after the owner says continue) holds the round count it was
  # granted at; the next checkpoint is 10 rounds later.
  # Lesson 132 (owner 2026-11-09 «الحد من الان 5 جولات ثم تقسيم»): the limit is baloot-state/fix-round-limit (single decision point,
  # default 5) and reaching it means SPLIT (owner pre-decided); the supervisor splits without asking. owner-continue-<pr> still extends.
  _lim=$(cat "$S/fix-round-limit" 2>/dev/null | tr -dc 0-9); _lim=${_lim:-5}
  _ceiling=$_lim; _continued=""
  if [ "$cnt" -ge "$_lim" ] && [ -e "$S/owner-continue-$fixpr" ]; then
    _ceiling=$(owner_grant continue "$fixpr" "$cnt" "$_lim") || {
      _ceiling=$_lim; log "PR #$fixpr: continuation invalid; migrate owner-continue-$fixpr to a bound, chained checkpoint grant"
    }
    [ "$_ceiling" -le "$_lim" ] || _continued=1
  fi
  if [ -z "$_infra_only" ] && [ "$cnt" -ge "$_ceiling" ]; then  # infrastructure-only execution consumes no writer allowance
    gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
    repair_checkpoint "$fixpr" round-limit "$S/evidence-$fixpr.md" || exit 1
    log "PR #$fixpr: $cnt fix rounds (limit $_lim); SPLIT CHECKPOINT (lessons 115/132), paused until the supervisor splits it"
    wake_sup "ckpt-$fixpr" "PR #$fixpr reached $cnt fix rounds (limit $_lim): SPLIT it now (owner rule, lesson 132; no question needed): split-$fixpr.md + slice packets, close as superseded. Evidence: baloot-state/evidence-$fixpr.md"
    exit 0
  fi
  # Lesson 91 (Aqar item 6): at round 3 and every 3 rounds after, the agent first gets ONE self-triage round; it escalates
  # only if that round says NEEDS SUPERVISOR or the PR fails again afterwards.
  SELFTRIAGE=""; _tri=$(cat "$S/selftriage-$fixpr" 2>/dev/null || echo -9)
  if [ "$cnt" -ge 3 ] && [ $((cnt - _tri)) -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    echo "$cnt" > "$S/selftriage-$fixpr"; SELFTRIAGE=1; log "PR #$fixpr: $cnt fix rounds; self-triage round before escalation (lesson 91)"
  fi
  if [ -z "${_continued:-}" ] && [ -z "$SELFTRIAGE" ] && [ "$cnt" -ge 3 ] && [ -z "$_gfresh" ] && [ -z "$_infra_only" ] && ! head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
    echo "$fixpr fix $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
    # mirror_esc above sends the control marker/notes; paired evidence uses its own publisher.
    log "PR #$fixpr escalated to supervisor after $cnt fix rounds"
    # Owner 2026-11-08: wake the supervisor session directly instead of waiting for its next watch (no-op without supervisor-session)
    _incident=${MIRROR_INCIDENT:-}
    _message="PR #$fixpr ESCALATED after $cnt fix rounds on ${BALOOT_HOST:-khalidWorks}. "
    _message+="Evidence: baloot-state/evidence-$fixpr.md; handle ESCALATE-$fixpr."
    wake_sup "esc-$fixpr" "$_message" "$fixpr" wake "$_incident"
    tg "🧭 PR #$fixpr فشل $cnt مرات؛ المشرف يحلل السبب الجذري، والباقي مكملين"; exit 0
  fi
fi
adopt=""
[ -z "$DED" ] && [ -z "$fixpr" ] && [ "$cap" = 0 ] && [ ! -s "$S/focus-only.txt" ] && adopt=$(gh pr list -R "$R" --state open --limit 100 --json number,author,labels \
  --jq '[.[] | select((.labels | map(.name) | index("autopilot")) | not) | select((.labels | map(.name) | (index("hold") or index("autopilot:hold"))) | not)] | sort_by([(.author.login | test("dependabot")), .number]) | .[0].number // empty')
# Supervisor 2026-10-29 (root fix): release Dependabot PRs held only for a requested rebase once a new head exists.
# Owner holds (no dependabot-rebase-requested-N file, e.g. #1699 eslint deferred to after launch) are never touched.
for rq in "$S"/dependabot-rebase-requested-*; do
  [ -e "$rq" ] || continue
  n=${rq##*-}
  st=$(gh pr view "$n" -R "$R" --json state,headRefOid --jq '.state+" "+.headRefOid' 2>/dev/null) || continue
  case "$st" in
    OPEN\ *) [ "${st#OPEN }" != "$(cat "$rq")" ] && { gh pr edit "$n" -R "$R" --remove-label autopilot:hold > /dev/null; rm -f "$rq"; log "PR #$n: Dependabot pushed a rebased head; released from hold"; } ;;
    *) rm -f "$rq" ;;
  esac
done
# Supervisor 2026-10-29 (root fix): PRs labelled hold/autopilot:hold are never adopted, and a PR left for the supervisor
# gets autopilot:hold, so idle slots stop re-adopting the same unresolvable PR (37 retries of #1698 that day).
# Owner rule: Dependabot PRs all touch package-lock.json, so only ONE of them is in the pipeline at a time;
# the next one starts only after the previous one merged (otherwise every merge redoes the others' work).
if [ -n "$adopt" ] && [ "$(gh pr view "$adopt" -R "$R" --json author --jq .author.login)" = "app/dependabot" ]; then
  # Read labels from the PR list itself (not the lagging --label search) so two slots never both take one.
  busy=$(gh pr list -R "$R" --state open --author app/dependabot --limit 100 --json number,labels --jq '[.[] | select(.labels | map(.name) | index("autopilot"))] | length')
  if [ "$busy" != 0 ]; then
    adopt=$(gh pr list -R "$R" --state open --limit 100 --json number,author,labels \
      --jq '[.[] | select((.labels | map(.name) | index("autopilot")) | not) | select((.labels | map(.name) | (index("hold") or index("autopilot:hold"))) | not) | select((.author.login | test("dependabot")) | not)] | sort_by(.number) | .[0].number // empty')
  fi
fi
if [ -n "$adopt" ]; then
  if claim_pr "$adopt"; then
    :
  else
    _claim_status=$?
    if [ "$_claim_status" = 75 ]; then
      log "PR #$adopt claim cleanup release failed; stopping selection with lease tracked"
      exit 0
    fi
    log "PR #$adopt $(claim_outcome_description adoption claim); skipping"
    adopt=""
  fi
fi
_cp=${fixpr:-$adopt}
if [ -n "$_cp" ] && [ -f "$S/github-ci-only-$_cp" ]; then  # owner exception #1527 c6699296350
  GATE_PROMPT='Owner exception (#1527 c6699296350) for this PR: do NOT run gate.py or any heavy suite locally. Before you commit run only git diff --check and the focused tests of the files you changed; GitHub CI judges the heavy lanes after push.'
fi
[ -n "$adopt" ] && { echo $$ > "$S/working-$adopt"; gh pr edit "$adopt" -R "$R" --add-label autopilot --add-label autopilot:preparing > /dev/null; }
fi
[ -z "$INITIAL_PENDING" ] && [ -z "$DED" ] && [ -z "$fixpr" ] && [ -z "$adopt" ] && [ "$cap" = 1 ] && exit 0
# Repo rule (OWNER-PARALLEL, raised by OWNER-2026-10-24-ACTIVE-TEN): at most ten actively worked A1/plan PRs. When full, do not clone or spend a Codex run on choosing.
if [ -z "$fixpr" ] && [ -z "$adopt" ]; then
  # Owner 2026-10-23: only ACTIVE work counts (claims being implemented + PRs being fixed); waiting PRs do not.
  active=$(gh pr list -R "$R" --state open --limit 100 --json labels --jq '[.[] | select(.labels | map(.name) | index("autopilot:preparing"))] | length')
  active=$(( ${active:-0} + $(ls "$S/claims" 2>/dev/null | wc -l) ))
  if [ "$active" -ge 10 ] && [ -z "$INITIAL_PENDING" ]; then log "ten A1/plan work items active (OWNER-2026-10-24-ACTIVE-TEN); waiting"; exit 0; fi
fi

