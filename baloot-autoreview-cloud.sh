#!/bin/bash
# Aqar CLOUD auto-review bridge (owner-approved 2026-11-06 «اعتمد»). Same candidate selection as baloot-autoreview.sh,
# but the heavy review runs in a pool of permanent Claude Code cloud sessions (autoreview/cloud/pool, one session id per line).
# Dispatch: claude -p "Claude review job ..." --cloud <sid> (fire-and-forget). Result: the reviewer posts ONE PR comment with
# `Claude review PASS at head <sha>` or `Claude review CHANGES REQUESTED at head <sha>`; this script polls it and does the local side effects
# (review.sh --mark | evidence + guidance + needs-fix label | follow-up queue items | aqar-log line).
# Local fallback qualification is tracked by G035; prefer the current cloud policy.
review_input() { # Disposition identity excludes labels changed by collection itself.
  local pr=$1 metadata discussion threads f
  metadata=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$pr" --jq '{title,body,base:.base.sha,head:.head.sha}') || return 1
  [ -n "$metadata" ] || return 1
  discussion=$(GH_NOCACHE=1 gh api "repos/$R/issues/$pr/comments?per_page=100" --paginate --slurp |
    jq -c '[.[][] | {id,body,updated_at}]') || return 1
  threads=$(GH_NOCACHE=1 gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{id,isResolved,comments(last:1){nodes{id,body,updatedAt}}}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$pr" --jq '.data.repository.pullRequest.reviewThreads') || return 1
  [ -n "$discussion" ] && [ -n "$threads" ] && [ "$threads" != null ] || return 1
  { printf '%s\n' "$metadata" "$discussion" "$threads"
    for f in "$S/evidence-$pr.md" "$S/guidance-$pr.md" "$S/required-$pr.txt"; do
      printf '%s\n' "${f##*/}"
      [ ! -e "$f" ] || cat "$f" || return 1
    done
  } | sha256sum | cut -d' ' -f1
}


# Current acceptance conditions are shared by collection, pending and shortcut paths.
review_pass_ready() {
  local bot threads
  bot=$( ( . "$A/mergegate.sh" > /dev/null 2>&1; GH_NOCACHE=1 bot_state "$1" "$2" ) 2>/dev/null ) || return 1
  [ "$bot" = clean ] || [ "$bot" = findings ] || return 1
  threads=$(GH_NOCACHE=1 gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$1" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null) || return 1
  [ "$threads" = 0 ]
}

review_candidates() {
  local rows slotrow
  rows=$(gh api "repos/$R/pulls?state=open&per_page=100" --paginate --jq '.[]|"\(.number) \(.head.sha) \([.labels[].name]|join(","))"') || return 1
  if [[ "${slot:-}" =~ ^[0-9]+$ ]]; then
    slotrow=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$slot" --jq 'select(.state == "open") | "\(.number) \(.head.sha) \([.labels[].name]|join(","))"') || return 1
    [ -z "$slotrow" ] || rows=$(printf '%s\n%s\n' "$slotrow" "$rows" | awk '!seen[$1]++')
  fi
  printf '%s\n' "$rows"
}

# Local mode imports only these helpers; sourcing has no writes or launches.
[ "${BASH_SOURCE[0]}" = "$0" ] || return 0

set -uo pipefail
# Baloot port: shadow by default; BALOOT2_SHADOW=0 is the explicit live-write opt-in.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview; C=$AR/cloud; S=$A/baloot-state; R=Khalid9814/baloot-platform
# A preview never consumes jobs, updates evidence or launches a publishing child.
# In particular, a remote reviewer cannot inherit a local shadow shell wrapper.
if [ "$BALOOT2_SHADOW" != 0 ] || [ -n "${DRYRUN:-}" ]; then
  printf '%s\n' 'cloud review preview: no collection, publication or dispatch'
  exit 0
fi
# The outer deadline also covers a stuck adapter or child helper.
if [ -z "${BALOOT_CLOUD_SCAN:-}" ]; then
  BALOOT_CLOUD_SCAN=1 exec timeout --kill-after=10 600 bash "$0" "$@"
fi
mkdir -p "$AR/done" "$C/busy" "$C/deferred" "$C/uncertain" "$C/results" "$C/deployments"
# Lesson 204 (owner 2026-11-10 «طبقه»): review-batch-<pr>-<head> markers (prep.sh, sup/review-batch.sh) older than 3 days are spent.
find "$S" -maxdepth 1 -name 'review-batch-*' -mmin +4320 -delete 2>/dev/null
LOG=$AR/autoreview.log
log(){ echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
alog(){ echo "$(date -u +%FT%TZ) $*" >> "$A/baloot-log.txt"; }
dispatch_outcome() {
  local event reported_attempt=${attempt:-}
  [ "$1" != deferred ] || reported_attempt=
  event=$(jq -cn --arg outcome "$1" --arg reason "$2" --arg pr "$n" --arg head "$h" \
    --arg session "${sid:-}" --arg attempt "$reported_attempt" --argjson timestamp "$(date +%s)" \
    '{outcome:$outcome,reason:$reason,pr:$pr,head:$head,session:$session,attempt:$attempt,timestamp:$timestamp}') || return 0
  printf '%s\n' "$event" >> "$C/dispatch-outcomes.jsonl"
  case "$1" in
    uncertain|failed|deferred) log "dispatch failed for #$n $event" ;;
    *) log "dispatch outcome #$n $event" ;;
  esac
  # Observation never controls dispatch or any merge/preparation gate.
  return 0
}
SHADOW_LOG=$A/baloot-log.txt; export SHADOW_LOG
. /home/khalid/work/baloot-autopilot3/sup/ghwrap.sh
# Preview returned before this point. Preserve query results and failures; the
# generic shadow wrapper mistakes GraphQL variables for a remote mutation.
gh() { timeout --kill-after=5 120 bash -c '_gh_call "$@"' _ "$@"; }
exec 8> "$AR/.scan.lock"; flock -n 8 || exit 0
[ -e "$AR/PAUSE" ] && exit 0
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
now=$(date +%s)

# Use the same reservation as prep on the authoritative host. claim.sh holds its
# global mutex only for the short reservation, never across a network operation.
REVIEW_CLAIM=
review_release() {
  [ -z "$REVIEW_CLAIM" ] || BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" release "$REVIEW_CLAIM" khalidWorks "$$"
  REVIEW_CLAIM=
}
review_claim() {
  review_release
  [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] || return 1
  BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" claim "$1" khalidWorks "$$" || return 1
  REVIEW_CLAIM=$1
}
trap review_release EXIT

needs_fix() {
  gh pr edit "$1" -R "$R" --remove-label autopilot:prepared --add-label autopilot:needs-fix >/dev/null 2>&1 || return 1
  [ "$(GH_NOCACHE=1 gh api "repos/$R/pulls/$1" --jq '[.labels[].name] | (index("autopilot:needs-fix") != null and index("autopilot:prepared") == null)')" = true ]
}

save_review_evidence() {
  local tmp
  tmp=$(mktemp "$S/.review-evidence.XXXXXX") || return 1
  cat > "$tmp" && mv -fT "$tmp" "$S/evidence-$n.md" || { rm -f "$tmp"; return 1; }
}

save_review_guidance() {
  local tmp
  tmp=$(mktemp "$S/.review-guidance.XXXXXX") || return 1
  # Deduplication never bypasses admission: a legacy or subsequently edited
  # draft with this marker must pass the same validator on every retry.
  if grep -qF "## AUTOREVIEW head $h job $t0 cursor $cursor" "$S/guidance-$n.md" 2>/dev/null; then
    cat > /dev/null
    cp "$S/guidance-$n.md" "$tmp" || { rm -f "$tmp"; return 1; }
  else
    { [ ! -e "$S/guidance-$n.md" ] || cat "$S/guidance-$n.md"; } > "$tmp" &&
      cat >> "$tmp" || { rm -f "$tmp"; return 1; }
  fi
  if ! timeout 120 bash "$A/sup/publish-guidance.sh" "$n" "$tmp" >> "$LOG" 2>&1; then
    cp "$tmp" "$C/results/${attempt:-legacy}.guidance-rejected.md"
    printf '%s review-guidance-rejected %s\n' "$n" "$C/results/${attempt:-legacy}.guidance-rejected.md" > "$S/ESCALATE-reviewguidance-$n"
    rm -f "$tmp"; return 1
  fi
  rm -f "$tmp"
}

publish_followups() ( # Proposal publication and registry acknowledgement are recoverable.
  local stage nf tid key dest tmp digest history
  stage=$(mktemp -d "$C/.followups.XXXXXX") || return 1
  trap 'rm -rf "$stage"' EXIT
  printf '%s\n' "$body" | awk -v n="$n" -v q="$stage" '
    /^## FOLLOWUP /{slug=$3; gsub(/[^a-z0-9-]/,"",slug); f=q "/02-followup-pr" n "-" slug ".md"; print "# FOLLOWUP PROPOSAL from cloud review of PR #" n ": " slug > f; print "GATE-MERGED: " n >> f; next}
    /^## /{f=""} f!=""{print >> f}' || return 1
  for nf in "$stage"/*.md; do
    [ -e "$nf" ] || continue
    tid=$(grep -m1 -oE 'PRRT_[A-Za-z0-9_-]+' "$nf") || return 1
    key=$tid
    mkdir -p "$S/followup-proposals" || return 1
    exec 6> "$S/.followup-registry.lock"; flock -w 5 6 || return 1
    dest="$S/followup-proposals/$key.md"
    # Never trust the registry alone: a legacy/incomplete registration is repaired.
    # Thread identity is the key; changed wording supersedes the proposal while
    # preserving both versions as content-addressed history for supervisor admission.
    history="$S/followup-proposals/history/$key"
    mkdir -p "$history" || return 1
    if [ -e "$dest" ]; then
      digest=$(sha256sum "$dest" | cut -d' ' -f1)
      cp -n "$dest" "$history/$digest.md" || return 1
    fi
    digest=$(sha256sum "$nf" | cut -d' ' -f1)
    cp -n "$nf" "$history/$digest.md" || return 1
    tmp=$(mktemp "$S/followup-proposals/.proposal.XXXXXX") || return 1
    cp "$nf" "$tmp" && mv -fT "$tmp" "$dest" || { rm -f "$tmp"; return 1; }
    tmp=$(mktemp "$S/.followup-registry.XXXXXX") || return 1
    { [ ! -e "$S/followup-registry.tsv" ] || awk -F '\t' -v key="$key" '$1 != key' "$S/followup-registry.tsv"; } > "$tmp" &&
      printf '%s\t%s\t%s\t%s\n' "$key" "$n" "$dest" "$(date -u +%FT%TZ)" >> "$tmp" &&
      mv -f "$tmp" "$S/followup-registry.tsv" || { rm -f "$tmp"; return 1; }
    exec 6>&-
  done
)

# ---- 1. collect results for busy, deferred and pending sessions ----
# A pending PASS retains its complete job coordinates and fetched result. It is
# processed by the ordinary collector, including bot gates and proposal publication.
for b in "$C"/busy/* "$C"/deferred/* "$C"/passpending-*; do
  review_release
  [ -e "$b" ] || continue
  sid=$(basename "$b"); read -r n h t0 cursor phase attempt input_id job_sid < "$b"; cursor=${cursor:-0}
  sid=${job_sid:-$sid}
  if [[ "$b" = "$C"/passpending-* && ! "$n" =~ ^[0-9]+$ ]]; then
    # Old pending files contained only a session name, with no result identity.
    # Archive rather than blessing that PASS or retaining an un-settleable marker.
    legacy=${b##*/passpending-}; _pn=${legacy%%-*}; _ph=${legacy#*-}
    if [[ "$_pn" =~ ^[0-9]+$ && "$_ph" =~ ^[0-9a-f]{40}$ ]]; then
      mv "$b" "$C/results/legacy-pending-$_pn-$_ph" || continue
      rm -f "$AR/done/$_pn-$_ph"
      printf '%s legacy-pending-rearmed %s\n' "$_pn" "$C/results/legacy-pending-$_pn-$_ph" > "$S/ESCALATE-reviewpending-$_pn"
      log "legacy pending PASS #$_pn archived; a fresh review is required"
      continue
    fi
  fi
  [[ "$n" =~ ^[0-9]+$ && "$h" =~ ^[0-9a-f]{40}$ && "$t0" =~ ^[0-9]+$ && "$cursor" =~ ^[0-9]+$ ]] || { log "malformed job retained: $b"; continue; }
  if [ $((now - t0)) -gt "${CLOUD_DEFER_SECONDS:-9000}" ]; then
    printf '%s review-reconciliation-timeout %s\n' "$n" "$b" > "$S/ESCALATE-reviewdeferred-$n"
    mv "$b" "$C/uncertain/$sid" || continue
    rm -f "$AR/done/$n-$h"
    log "review failed for #$n: reconciliation timeout; $sid quarantined"
    continue
  fi
  # Cursors alone do not identify an attempt. A late comment from a previous
  # job cannot satisfy the new attempt/input pair, even on the same commit.
  comments=$(gh api --paginate --slurp "repos/$R/issues/$n/comments?per_page=100" 2>/dev/null) || continue
  result=$(printf '%s' "$comments" | jq -c --arg h "$h" --arg a "${attempt:-}" --arg i "${input_id:-}" --argjson cursor "$cursor" '
    [.[][] | select(.id > $cursor) | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))
      | select($a != "" and $i != "")
      | select((.body | split("\n") | index("REVIEW-ATTEMPT: " + $a)) != null)
      | select((.body | split("\n") | index("REVIEW-INPUT: " + $i)) != null)] | max_by(.id) // empty') || continue
  body=$(printf '%s' "$result" | jq -r '.body // empty') || continue
  if [ "${phase:-}" = pending ]; then
    latest=$(printf '%s' "$comments" | jq -r --arg h "$h" '[.[][] | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))] | max_by(.id) | if (.body // "" | contains("Claude review CHANGES REQUESTED at head " + $h)) then .id else 0 end') || continue
    saved=$(jq -r '.id // 0' "$C/results/$attempt.json" 2>/dev/null) || saved=0
    if [ "${latest:-0}" -gt "$saved" ] && [ "$(printf '%s' "$result" | jq -r '.id // 0')" != "$latest" ]; then
      rm -f "$b" "$AR/done/$n-$h"
      log "pending PASS #$n superseded by CHANGES comment $latest; review re-armed"
      continue
    fi
  fi
  if [ -z "$body" ]; then
    # head moved or PR closed -> free the session
    cur=$(gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null)
    if [ -n "$cur" ] && [ "$cur" != "open $h" ]; then
      mv "$b" "$C/uncertain/$sid" || continue
      printf '%s stale-remote-job %s\n' "$n" "$sid" > "$S/ESCALATE-reviewdispatch-$n"
      log "cloud #$n ${h:0:8} stale ($cur); $sid quarantined until remote completion"
      continue
    fi
    if [ $((now - t0)) -gt 4500 ]; then
      mkdir -p "$C/uncertain" && mv "$b" "$C/uncertain/$sid" || continue
      printf '%s ambiguous-dispatch %s\n' "$n" "$sid" > "$S/ESCALATE-reviewdispatch-$n"
      log "dispatch failed for #$n: ${phase:-legacy} job timed out; $sid quarantined until reconciled"
    fi
    continue
  fi
  # A result may arrive after closure or a replacement push. Validate every
  # result, including CHANGES and non-batch jobs, before any PR side effect.
  if ! review_claim "$n"; then
    case "$b" in "$C"/deferred/*) ;; *) mv "$b" "$C/deferred/$n-$h";; esac
    continue
  fi
  cur=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null)
  [ -n "$cur" ] || continue
  if [ "$cur" != "open $h" ]; then
    log "cloud #$n ${h:0:8} verdict superseded ($cur); freeing $sid"
    rm -f "$b"; touch "$AR/done/$n-$h"; continue
  fi
  _result_tmp=$(mktemp "$C/results/.result.XXXXXX") || continue
  printf '%s\n' "$result" > "$_result_tmp" && mv -fT "$_result_tmp" "$C/results/$attempt.json" || { rm -f "$_result_tmp"; continue; }
  v=$(printf '%s\n' "$body" | grep -m1 -oE "^Claude review (PASS|CHANGES REQUESTED) at head $h" | awk '{print ($3=="PASS") ? "PASS" : "CHANGES"}')
  ts=$(date -u +%FT%TZ)
  # Lesson 204 (owner 2026-11-10 «طبقه»): a head in a review batch is reviewed while a prep slot still holds the PR (autopilot:preparing:
  # its pre-review or a fix round runs). Applying the verdict then would race the slot's own label/evidence writes, so it is DEFERRED:
  # the session is freed at once and the verdict is applied by a later scan, unchanged, once the slot let go. A deferred verdict whose
  # head moved meanwhile is superseded (that fix round already used the combined evidence; the new head gets its own batch review).
  if [ -e "$S/review-batch-$n-$h" ]; then
    _bs=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha) \([.labels[].name] | index("autopilot:preparing") != null)"' 2>/dev/null)
    case "$b" in "$C"/deferred/*) _bd=1;; *) _bd="";; esac
    [ -n "$_bs" ] || continue
    if [ -n "$_bd" ] && [ "${_bs% *}" != "open $h" ]; then
      rm -f "$b"; touch "$AR/done/$n-$h"; log "cloud #$n ${h:0:8} deferred verdict ${v:-none} superseded ($_bs)"; continue
    fi
    if [ "${_bs##* }" = true ]; then
      [ -n "$_bd" ] || { mv -f "$b" "$C/deferred/$n-$h"; log "cloud #$n ${h:0:8} verdict ${v:-none} deferred: a prep slot holds the PR (review batch); $sid freed"; }
      continue
    fi
  fi
  if [ "$v" = PASS ]; then
    # Lesson 210 (#1716/#1717 2026-11-10: cloud PASS accepted, then the Codex bot posted P1/P2 threads on the SAME head and the merge
    # slot sent the PR back after CI had started): a cloud PASS counts only once the bot review on that head is COMPLETED (bot_state
    # clean|findings, merge-gate helper). While the bot is still 'none' the verdict waits in deferred/ (session freed), re-checked each scan.
    _bot=$( ( . "$A/mergegate.sh" > /dev/null 2>&1; GH_NOCACHE=1 bot_state "$n" "$h" ) 2>/dev/null )
    if [ "$_bot" != clean ] && [ "$_bot" != findings ]; then
      case "$b" in "$C"/deferred/*|"$C"/passpending-*) ;; *) mv -f "$b" "$C/deferred/$n-$h"; log "cloud #$n ${h:0:8} PASS held: Codex bot not complete on this head (lesson 210); $sid freed";; esac
      continue
    fi
    # Lesson 88 (Aqar item 11): a PASS while review threads are unresolved is not a PASS (fail closed on API error).
    ut=$(gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$n" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null)
    if [ -z "$ut" ]; then log "cloud #$n ${h:0:8} PASS but threads unreadable; will retry"; continue; fi
    if ! review_pass_ready "$n" "$h"; then
      { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer gave PASS on $h but $ut review thread(s) are unresolved. Answer each with evidence and resolve it, or fix it."; } | save_review_evidence || { log "evidence publication failed #$n; verdict retained"; continue; }
      needs_fix "$n" || { log "needs-fix transition failed #$n; verdict retained"; continue; }
      printf '%s\n' "$n $h $t0 $cursor pending $attempt $input_id $sid" > "$C/passpending-$n-$h" || continue
      [ "$b" = "$C/passpending-$n-$h" ] || rm -f "$b"
      alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads; PASS pending)"; continue
    fi
    publish_followups || { log "follow-up publication failed #$n; reconciliation retained"; continue; }
    # deep review 2026-11-08: a failed mark must not be lost (keep the busy file; the next scan collects it again)
    if ! timeout 120 bash "$A/sup/review.sh" "$n" --mark >> "$LOG" 2>&1; then log "mark failed #$n ${h:0:8}; will retry"; continue; fi
    alog "AUTOREVIEW #$n ${h:0:8} PASS (cloud $sid)"
  elif [ "$v" = CHANGES ]; then
    blk=$(printf '%s\n' "$body" | awk '/^## Blocking findings/{f=1;next} /^## /{f=0} f')
    rep=$(printf '%s\n' "$body" | awk '/^## Repair guidance/{f=1;next} /^## /{f=0} f')
    findings=$(printf '%s\n' "$body" | sed -n 's/^REVIEW-FINDINGS: //p')
    if [ -z "$blk" ] || [ -z "$rep" ] || ! printf '%s' "$findings" | jq -e '
      type == "array" and length > 0 and all(.[];
        (.path | type == "string" and test("^[A-Za-z0-9_./-]+$") and
          (startswith("/") | not) and (split("/") | all(. != ".." and . != ""))) and
        (.line | type == "number" and . > 0 and floor == .) and
        (.reason | type == "string" and test("\\S")))' > /dev/null 2>&1; then
      printf '%s malformed-review %s\n' "$n" "$C/results/$attempt.json" > "$S/ESCALATE-reviewinvalid-$n"
      log "malformed CHANGES #$n; reviewer infrastructure, result retained"
      continue
    fi
    { echo; echo "## AUTOREVIEW head $h job $t0 cursor $cursor"; echo "Collected $ts (cloud)"; echo "### Blocking findings"; printf '%s\n' "$blk"; echo "### Repair guidance"; printf '%s\n' "$rep"; } | save_review_guidance || { log "guidance publication failed #$n; verdict retained"; continue; }
    { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer, head $h:"; printf '%s\n' "$blk"; } | save_review_evidence || { log "evidence publication failed #$n; verdict retained"; continue; }
    needs_fix "$n" || { log "needs-fix transition failed #$n; verdict retained"; continue; }
    one=$(printf '%s\n' "$blk" | grep -m1 -E '[A-Za-z]' | cut -c1-140)
    alog "AUTOREVIEW #$n ${h:0:8} CHANGES (cloud $sid) $one"
  else
    # deep review 2026-11-08: no verdict line for this head -> keep waiting (never mark the head done without a verdict)
    continue
  fi
  # The supervisor completes admission before proposals can enter an executable queue.
  publish_followups || { log "follow-up proposal publication failed #$n; verdict retained"; continue; }
  _input=$(review_input "$n") || continue
  printf '%s\n' "$_input" > "$AR/done/$n-$h" || continue
  rm -f "$b"
  log "done review #$n ${h:0:8} cloud=$sid VERDICT ${v:-NO-VERDICT}"
done

review_release
# ---- 2. dispatch new jobs to free sessions ----
free=$(grep -vE '^\s*(#|$)' "$C/pool" 2>/dev/null | while read -r sid _; do [ -e "$C/busy/$sid" ] || [ -e "$C/uncertain/$sid" ] || echo "$sid"; done)
[ -n "$free" ] || exit 0
[ -n "${NODISPATCH:-}" ] && exit 0
slot=$(awk '{print $1}' "$S/current" 2>/dev/null || true)
rows=$(review_candidates 2>/dev/null) || exit 0
ordered=$( { printf '%s\n' "$rows" | grep 'autopilot:first'; printf '%s\n' "$rows" | grep -v 'autopilot:first'; } )
while read -r n h l; do
  [ -n "${n:-}" ] || continue
  sid=$(printf '%s\n' "$free" | head -1); [ -n "$sid" ] || break
  case ",$l," in *,autopilot:hold,*) continue;; esac
  # the merge-slot PR loses its prepared label while in the slot; it is still reviewed (merge_gate needs its exact head)
  # Lesson 204: a head with a review-batch marker (written by the prep slot when its pre-review starts) is reviewed before it is prepared.
  [ "$n" = "$slot" ] || case ",$l," in *,autopilot:prepared,*|*,autopilot:ready,*) ;; *) [ -e "$S/review-batch-$n-$h" ] || continue;; esac
  # Supervisor 2026-11-06: merge_gate now requires a Claude review PASS line on the EXACT merge-slot head (owner report on
  # #1965/#1972). The slot head usually changes in the slot (merge with main + regenerated files), so the slot PR is reviewed
  # again unless a marker for that exact head already exists; the net-diff shortcuts below only apply outside the slot.
  # A pending PASS must be settled by the thread-resolution loop above.
  [ -e "$C/passpending-$n-$h" ] && continue
  # An owned attempt cannot be bypassed by an older markable PASS.
  [ -e "$C/deferred/$n-$h" ] && continue   # lesson 204: its verdict is in, waiting to be applied
  [ ! -e "$AR/run-$n-$h.lock" ] || flock -n "$AR/run-$n-$h.lock" true || continue   # a local review of this head is still running (switch-over)
  grep -lqs "^$n $h " "$C"/busy/* "$C"/uncertain/* 2>/dev/null && continue
  # Re-fetch and re-mark legacy or edited evidence before any dispatch shortcut.
  # A three-column row or a completed cloud job never substitutes for this check.
  if review_pass_ready "$n" "$h" && timeout 120 bash "$A/sup/review.sh" "$n" --check > /dev/null 2>&1; then continue; fi
  if review_pass_ready "$n" "$h" && review_claim "$n" && timeout 120 bash "$A/sup/review.sh" "$n" --mark > /dev/null 2>&1; then
    review_release
    log "re-marked fetched PASS #$n ${h:0:8}"
    continue
  fi
  review_release
  if [ -e "$AR/done/$n-$h" ]; then
    [ "$(cat "$AR/done/$n-$h")" != STOP ] || continue
    _input=$(review_input "$n") || continue
    [ "$(cat "$AR/done/$n-$h")" != "$_input" ] || continue
  fi
  rounds=$(grep -ac "fixing PR #$n " "$A/baloot-log.txt")
  # Owner 2026-11-08 («اي مشكلة تصير للوكلاء ... لازم نعكسها بالقواعد»): the cloud reviewers' system prompt is fixed at session
  # creation, so every job carries the CURRENT standing lessons; the reviewer enforces them as review criteria (a violation is a finding).
  # Owner 2026-11-11 DAILY-POLISH P1: the job carries a DIGEST of the lessons (number + first 220 characters each, sup/lessons-digest.py,
  # rebuilt here every run) instead of the full ~140 KB file; the reviewer asks the supervisor for any full text. If no digest can be
  # read, the full file is sent as before (fail safe, never an empty lesson block).
  _policy=$(mktemp -d "$C/.policy.XXXXXX") || continue
  if ! cp "$A/rules/standing-lessons.md" "$_policy/source.md" || [ ! -s "$_policy/source.md" ]; then
    dispatch_outcome deferred lessons-unavailable; rm -rf "$_policy"; continue
  fi
  if ! cp "$C/system.md" "$_policy/system.md" || [ ! -s "$_policy/system.md" ]; then
    dispatch_outcome deferred system-policy-unavailable; rm -rf "$_policy"; continue
  fi
  _system=$(cat "$_policy/system.md")
  _system_sha=$(sha256sum "$_policy/system.md" | cut -d' ' -f1)
  _policy_sha=$(sha256sum "$_policy/source.md" | cut -d' ' -f1)
  _lhead="STANDING LESSONS (current source sha256 $_policy_sha; enforce every operative rule):"
  if timeout 30 /usr/bin/python3 "$A/sup/lessons-digest.py" "$_policy/source.md" "$_policy/digest.md" > /dev/null 2>&1 && [ -s "$_policy/digest.md" ]; then
    _lessons=$(cat "$_policy/digest.md")
  else
    _lessons=$(cat "$_policy/source.md")
    log "digest rebuild failed; using current full policy #$n"
  fi
  rm -rf "$_policy"
  [ -n "$_lessons" ] || { dispatch_outcome deferred empty-policy; continue; }
  jobmsg=$(printf 'Claude review job pr=%s sha=%s rounds=%s\n\nMANDATORY GATES: scope, size, required checks, CI consumer coverage, freshness, safety and governance always block, including when first found in a later review; convergence never demotes them.\n\nFOLLOWUP RULE (lesson 107): every "## FOLLOWUP <slug>" block you write MUST contain a line "THREAD-ID: <the GitHub review thread id PRRT_...>" it defers, and after deferring leave the thread OPEN and visible; acceptance requires both agents on the exact head. Resolve only after verifying an implemented fix.\n\n%s\n%s\n' \
    "$n" "$h" "$rounds" "$_lhead" "$_lessons")
  jobmsg+=$'\n\n'"CURRENT REVIEW POLICY sha256 $_system_sha (supersedes earlier session instructions):"$'\n'"$_system"
  jobmsg+=$'\n\n'"For CHANGES include a single REVIEW-FINDINGS: JSON array with nonempty path, positive integer line and concrete reason for every blocking finding."
  # Lesson 282: the job message embeds the standing lessons (133 KB > Linux MAX_ARG_STRLEN 128 KiB), so passing it as one argv
  # element failed with E2BIG ("Argument list too long") and no cloud review was dispatched for hours. Feed it on stdin instead.
  cursor=$(GH_NOCACHE=1 gh api "repos/$R/issues/$n/comments?per_page=100" --paginate --slurp | jq '[.[][] .id] | max // 0') || continue
  [[ "$cursor" =~ ^[0-9]+$ ]] || continue
  jobmsg+=$'\n\n'"REVIEW ATTEMPT: publish a NEW verdict comment for this job (comment id greater than $cursor); do not edit an earlier attempt's verdict."
  attempt=$(python3 -c 'import uuid; print(uuid.uuid4().hex)') || continue
  input_id=$(review_input "$n") || continue
  jobmsg+=$'\n\n'"Copy these exact identity lines into your NEW verdict comment:"$'\n'"REVIEW-ATTEMPT: $attempt"$'\n'"REVIEW-INPUT: $input_id"
  _receipt=$(mktemp "$C/deployments/.receipt.XXXXXX") || continue
  jq -n --arg attempt "$attempt" --arg session "$sid" --arg head "$h" --arg input "$input_id" --arg policy "$_system_sha" --arg lessons "$_policy_sha" --argjson time "$now" \
    '{attempt:$attempt,session:$session,head:$head,input_sha256:$input,policy_sha256:$policy,lessons_sha256:$lessons,dispatched_at:$time}' > "$_receipt" &&
    mv -fT "$_receipt" "$C/deployments/$attempt.json" || { rm -f "$_receipt"; continue; }
  # A reservation survives a crash or an ambiguous remote acknowledgement. The
  # session cannot be assigned again until its result or an explicit reconciliation.
  _reservation=$(mktemp "$C/busy/.reserve.XXXXXX") || continue
  printf '%s\n' "$n $h $now $cursor reserved $attempt $input_id $sid" > "$_reservation" &&
    ln "$_reservation" "$C/busy/$sid" || { rm -f "$_reservation"; continue; }
  rm -f "$_reservation"
  _phase=uncertain
  if printf '%s' "$jobmsg" | timeout --kill-after=5 "${CLOUD_DISPATCH_TIMEOUT:-120}" claude -p --cloud "$sid" >> "$C/dispatch.log" 2>&1; then
    _phase=acknowledged
    dispatch_outcome acknowledged accepted
    log "launch review #$n ${h:0:8} cloud=$sid rounds=$rounds"
  else
    dispatch_outcome uncertain adapter-no-acknowledgement
  fi
  _reservation=$(mktemp "$C/busy/.ack.XXXXXX") || continue
  printf '%s\n' "$n $h $now $cursor $_phase $attempt $input_id $sid" > "$_reservation" && mv -f "$_reservation" "$C/busy/$sid" || { rm -f "$_reservation"; continue; }
  free=$(printf '%s\n' "$free" | grep -vx "$sid" || true)

done <<< "$ordered"

exit 0
