#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Aqar CLOUD auto-review bridge (owner-approved 2026-11-06 «اعتمد»). Same candidate selection as baloot-autoreview.sh,
# but the heavy review runs in a pool of permanent Claude Code cloud sessions (autoreview/cloud/pool, one session id per line).
# Dispatch: claude -p "Claude review job ..." --cloud <sid> (fire-and-forget). Result: the reviewer posts ONE PR comment with
# `Claude review PASS at head <sha>` or `Claude review CHANGES REQUESTED at head <sha>`; this script polls it and does the local side effects
# (review.sh --mark | evidence + guidance + needs-fix label | follow-up queue items | aqar-log line).
# Local fallback qualification is tracked by G035; prefer the current cloud policy.
review_input() { # Disposition identity excludes labels changed by collection itself.
  if declare -F resource_evidence_leases >/dev/null; then resource_evidence_leases "$S/evidence-$1.md" "$A/baloot-runs" || return 1; fi
  python3 "$A/sup/review_contract.py" snapshot --state "$S" --pr "$1"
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
. "$A/sup/resource-lifetime.sh"
resource_lease "$C" || exit 1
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
export -f gh
exec 8> "$AR/.scan.lock"; flock -n 8 || exit 0
[ -e "$AR/PAUSE" ] && exit 0
export PATH=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin}:/usr/local/bin:/usr/bin:/bin
now=$(date +%s)
if [ "${1:-}" = --reconcile-session ]; then
  [[ "${2:-}" =~ ^[A-Za-z0-9_-]{1,128}$ ]] && [ "${3:-}" = --remote-complete ] || exit 2
  _session=$2; _held="$C/uncertain/$_session"
  [ -f "$_held" ] || exit 2
  read -r _pr _head _ < "$_held"
  mv "$_held" "$C/results/reconciled-$_session-$now" || exit 1
  if [[ "$_pr" =~ ^[1-9][0-9]*$ && "$_head" =~ ^[0-9a-f]{40}$ ]]; then rm -f "$AR/done/$_pr-$_head"; fi
  rm -f "$S/ESCALATE-reviewjob-$_session"
  log "supervisor confirmed remote completion for $_session; custody archived and review rearmed"
  exit 0
fi

# Use the same reservation as prep on the authoritative host. claim.sh holds its
# global mutex only for the short reservation, never across a network operation.
REVIEW_CLAIM=
REVIEW_CLAIM_GENERATION=
review_release() {
  [ -z "$REVIEW_CLAIM" ] || BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" release "$REVIEW_CLAIM" khalidWorks "$$" "$REVIEW_CLAIM_GENERATION"
  REVIEW_CLAIM=
  REVIEW_CLAIM_GENERATION=
}
review_claim() {
  review_release
  [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] || return 1
  REVIEW_CLAIM_GENERATION=$(BALOOT_STATE="$S" timeout 35 bash "$A/sup/claim.sh" claim "$1" khalidWorks "$$") || return 1
  REVIEW_CLAIM=$1
}
trap review_release EXIT

cloud_publish() {
  python3 "$A/sup/lease-publish.py" --state "$S" --pr "$n" --host khalidWorks --pid $$ --generation "$REVIEW_CLAIM_GENERATION" --expected-head "$h" -- "$@"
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
  gh pr edit "$n" -R "$R" --remove-label autopilot:needs-fix --add-label autopilot:prepared >/dev/null || return 1
  current=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq ".head.sha == \"$h\" and ([.labels[].name] | index(\"autopilot:prepared\") != null and index(\"autopilot:needs-fix\") == null)") || return 1
  [ "$current" = true ] && [ "$(review_pending_identity)" = "$(cat "$guard")" ] || return 1
  rm "$S/evidence-$n.md" || return 1
  rm -f "$guard"
}

save_review_evidence() {
  local tmp
  tmp=$(mktemp "$S/.review-evidence.XXXXXX") || return 1
  cat > "$tmp" || { rm -f "$tmp"; return 1; }
  python3 "$A/sup/review_contract.py" output --state "$S" --pr "$n" --head "$h" --attempt "$attempt" --source-id "$publication_id" --kind evidence --file "$tmp" || { rm -f "$tmp"; return 1; }
  cloud_publish mv -fT "$tmp" "$S/evidence-$n.md" || { rm -f "$tmp"; return 1; }
}

save_review_guidance() {
  local tmp block
  tmp=$(mktemp "$S/.review-guidance.XXXXXX") || return 1
  block=$(mktemp "$C/results/.guidance-block.XXXXXX") || { rm -f "$tmp"; return 1; }
  cat > "$block" || { rm -f "$tmp" "$block"; return 1; }
  python3 "$A/sup/review_contract.py" output --state "$S" --pr "$n" --head "$h" --attempt "$attempt" --source-id "$publication_id" --kind guidance --file "$block" || { rm -f "$tmp" "$block"; return 1; }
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

publish_followups() ( # Proposal publication and registry acknowledgement are recoverable.
  local stage nf tid key dest tmp digest history
  stage=$(mktemp -d "$C/.followups.XXXXXX") || return 1
  trap 'rm -rf "$stage"' EXIT
  # Parse Markdown sections independently, then stage by their thread identity.
  printf '%s\n' "$body" > "$stage/body.md" || return 1
  python3 - "$stage" "$n" <<'FOLLOWUPS' || return 1
import re,sys
from pathlib import Path
from markdown_it import MarkdownIt
root=Path(sys.argv[1]);lines=(root/'body.md').read_text().splitlines(keepends=True)
tokens=MarkdownIt().parse(''.join(lines));sections=[];seen=set()
headings=[(t.map[0],tokens[i+1].content) for i,t in enumerate(tokens) if t.type=='heading_open' and t.tag=='h2']
for i,(start,title) in enumerate(headings):
    if not title.startswith('FOLLOWUP '):continue
    end=headings[i+1][0] if i+1<len(headings) else len(lines)
    block=''.join(lines[start+1:end]);ids=[line for line in block.splitlines() if line.startswith('THREAD-ID:')]
    if len(ids)!=1 or not re.fullmatch(r'THREAD-ID: PRRT_[A-Za-z0-9_-]+',ids[0]):
        raise ValueError('FOLLOWUP requires one unambiguous THREAD-ID')
    tid=ids[0].removeprefix('THREAD-ID: ')
    if tid in seen:raise ValueError('duplicate FOLLOWUP thread identity')
    seen.add(tid);sections.append((tid,title,block))
for tid,title,block in sections:
    (root/(tid+'.md')).write_text('# FOLLOWUP PROPOSAL from cloud review of PR #'+sys.argv[2]+': '+title+'\nGATE-MERGED: '+sys.argv[2]+'\n'+block)
FOLLOWUPS
  rm -f "$stage/body.md"
  for nf in "$stage"/*.md; do
    [ -e "$nf" ] || continue
    tid=${nf##*/}; tid=${tid%.md}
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
  _parsed=$(python3 - "$b" "$now" <<'JOB'
import re,sys
from pathlib import Path
raw=Path(sys.argv[1]).read_bytes()
if len(raw)>2048:raise ValueError('oversized review job')
f=raw.decode().split()
if len(f)!=8:raise ValueError('review job needs eight fields')
n,h,t,c,phase,attempt,identity,sid=f
if Path(sys.argv[1]).parent.name=='busy' and Path(sys.argv[1]).name!=sid:raise ValueError('job session differs from custody filename')
for value in (n,t,c):
    if not re.fullmatch(r'[0-9]{1,19}',value):raise ValueError('invalid bounded decimal job field')
n,t,c=(int(v,10) for v in (n,t,c))
if not (0<n<2**31 and 0<t<=int(sys.argv[2])+300 and 0<=c<2**63):raise ValueError('review job numeric domain')
if not re.fullmatch('[0-9a-f]{40}',h) or not re.fullmatch('[0-9a-f]{64}',identity):raise ValueError('review job hashes')
if phase not in ('reserved','acknowledged','uncertain','pending'):raise ValueError('unknown review job phase')
if not all(re.fullmatch(r'[A-Za-z0-9_-]{1,128}',v) for v in (attempt,sid)):raise ValueError('invalid attempt/session')
print(n,h,t,c,phase,attempt,identity,sid)
JOB
  ) || {
    # Custody survives malformed metadata; only explicit remote reconciliation
    # can free the named session. Preserve the exact original bytes.
    if [[ "$b" = "$C"/busy/* ]]; then sid=${b##*/}; fi
    [[ "$sid" =~ ^[A-Za-z0-9_-]{1,128}$ ]] || sid=${b##*/}
    _quarantine="$C/uncertain/$sid"
    [ ! -e "$_quarantine" ] || _quarantine="$C/results/malformed-$sid-$now"
    mv "$b" "$_quarantine" || continue
    printf 'malformed review job preserved at %s; verify remote session completion, then run --reconcile-session %s --remote-complete to rearm\n' "$_quarantine" "$sid" > "$S/ESCALATE-reviewjob-$sid"
    log "malformed job quarantined: $_quarantine"; continue
  }
  read -r n h t0 cursor phase attempt input_id sid <<< "$_parsed"
  comments=$(gh api --paginate --slurp "repos/$R/issues/$n/comments?per_page=100" 2>/dev/null) || continue
  if printf '%s' "$comments" | python3 "${AR%/autoreview}/sup/review-evidence.py" --state "$S" --pr "$n" --head "$h" --terminal --attempt "$attempt" --input "$input_id" --session "$sid" --cursor "$cursor"; then
    rm -f "$b" "$AR/done/$n-$h"
    log "cloud #$n terminal infrastructure/STALE completed attempt=$attempt; session $sid re-armed"
    continue
  fi
  if [ $((now - t0)) -gt "${CLOUD_DEFER_SECONDS:-9000}" ]; then
    printf '%s review-reconciliation-timeout %s\n' "$n" "$b" > "$S/ESCALATE-reviewdeferred-$n"
    mv "$b" "$C/uncertain/$sid" || continue
    rm -f "$AR/done/$n-$h"
    log "review failed for #$n: reconciliation timeout; $sid quarantined"
    continue
  fi
  # Cursors alone do not identify an attempt. A late comment from a previous
  # job cannot satisfy the new attempt/input pair, even on the same commit.
  result=$(printf '%s' "$comments" | jq -c --arg h "$h" --arg a "${attempt:-}" --arg i "${input_id:-}" --argjson cursor "$cursor" '
    [.[][] | select(.id > $cursor) | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))
      | select($a != "" and $i != "")
      | select((.body | split("\n") | index("REVIEW-ATTEMPT: " + $a)) != null)
      | select((.body | split("\n") | index("REVIEW-INPUT: " + $i)) != null)] | max_by(.id) // empty') || continue
  body=$(printf '%s' "$result" | jq -r '.body // empty') || continue
  if [ -n "$body" ]; then
    # Every owned phase obeys the current same-head disposition, rather than
    # replaying a result superseded by another attempt or review channel.
    latest=$(printf '%s' "$comments" | jq -r --arg h "$h" '[.[][] | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))] | max_by([.created_at // "", .id]) | .id // 0') || continue
    if [ "$(printf '%s' "$result" | jq -r '.id // 0')" != "$latest" ]; then
      printf '%s\n' "$result" > "$C/results/$attempt.superseded.json" || continue
      rm -f "$b" "$AR/done/$n-$h"
      log "owned review #$n superseded by comment $latest; re-armed"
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
  # Collector alone binds fetched publication coordinates to the owned deployment.
  _publication_rc=0
  python3 "$A/sup/review_contract.py" publish --state "$S" --pr "$n" --head "$h" \
      --comment "$C/results/$attempt.json" --deployment "$S/review-deployments/$attempt.json" || _publication_rc=$?
  if [ "$_publication_rc" = 3 ]; then
    mv "$C/results/$attempt.json" "$C/results/$attempt.stale-input.json"
    rm -f "$b" "$AR/done/$n-$h"
    log "owned review inputs changed #$n; result retired and review rearmed"
    continue
  elif [ "$_publication_rc" != 0 ]; then
    log "review publication/coverage refused #$n; result retained for recovery"
    continue
  fi
  publication_id=$(printf '%s' "$result" | jq -r '.id') || continue
  v=$(printf '%s\n' "$body" | grep -oE "^Claude review (PASS|CHANGES REQUESTED) at head $h" | tail -1 | awk '{print ($3=="PASS") ? "PASS" : "CHANGES"}')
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
      if [ ! -f "$C/results/$attempt.pending-identity" ]; then
        _pending=$(mktemp "$C/results/.pending.XXXXXX") || continue
        { echo "# Why PR #$n left the queue (review, $ts)"; echo "REVIEW-PENDING: $attempt $h"; echo "Cloud reviewer gave PASS on $h but $ut review thread(s) are unresolved. Answer each with evidence and resolve it, or fix it."; } > "$_pending" &&
          mv -fT "$_pending" "$C/results/$attempt.pending-evidence.md" || { rm -f "$_pending"; continue; }
        # Exclusive creation preserves any independent blocker that predates
        # the pending PASS. The pending disposition still has its own channel.
        python3 "$A/sup/review_contract.py" output --state "$S" --pr "$n" --head "$h" --attempt "$attempt" --source-id "$publication_id" --kind evidence --file "$C/results/$attempt.pending-evidence.md" || continue
        if [ ! -e "$S/evidence-$n.md" ] && [ ! -L "$S/evidence-$n.md" ]; then
          _pending_copy=$(mktemp "$S/.pending-evidence.XXXXXX") || continue
          if ! cp "$C/results/$attempt.pending-evidence.md" "$_pending_copy" ||
              ! ln "$_pending_copy" "$S/evidence-$n.md"; then
            rm -f "$_pending_copy"; continue
          fi
          rm -f "$_pending_copy"
        fi
        review_pending_identity > "$C/results/$attempt.pending-identity" || continue
      fi
      [ "$(review_pending_identity)" = "$(cat "$C/results/$attempt.pending-identity")" ] || { log "pending PASS #$n retains a newer blocker"; continue; }
      python3 "$A/sup/primary_evidence.py" seal "$S/evidence-$n.md" "$n" "$h" "$attempt" || continue
    needs_fix "$n" || { log "needs-fix transition failed #$n; verdict retained"; continue; }
      printf '%s\n' "$n $h $t0 $cursor pending $attempt $input_id $sid" > "$C/passpending-$n-$h" || continue
      [ "$b" = "$C/passpending-$n-$h" ] || rm -f "$b"
      alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads; PASS pending)"; continue
    fi
    publish_followups || { log "follow-up publication failed #$n; reconciliation retained"; continue; }
    # deep review 2026-11-08: a failed mark must not be lost (keep the busy file; the next scan collects it again)
    if ! timeout 120 bash "$A/sup/review.sh" "$n" --mark >> "$LOG" 2>&1; then log "mark failed #$n ${h:0:8}; will retry"; continue; fi
    settle_pending_pass || { log "pending PASS queue reconciliation deferred #$n"; continue; }
    alog "AUTOREVIEW #$n ${h:0:8} PASS (cloud $sid)"
  elif [ "$v" = CHANGES ]; then
    blk=$(printf '%s\n' "$body" | awk '/^## Blocking findings/{f=1;next} /^## /{f=0} f')
    rep=$(printf '%s\n' "$body" | awk '/^## Repair guidance/{f=1;next} /^## /{f=0} f')
    findings=$(printf '%s\n' "$body" | sed -n 's/^REVIEW-FINDINGS: //p')
    printf '%s\n' "$findings" > "$C/results/$attempt.findings.json" || continue
    if [ -z "$rep" ] || ! blk=$(python3 - "$C/results/$attempt.findings.json" "$R" "$n" "$h" "$C/deployments/$attempt.json" "$attempt" "$input_id" <<'FINDINGS'
import base64,json,subprocess,sys
from pathlib import Path,PurePosixPath
from urllib.parse import quote
from jsonschema import Draft7Validator
schema={"type":"array","minItems":1,"maxItems":100,"items":{"type":"object","required":["line","reason"],"properties":{
    "path":{"type":"string","minLength":1},"target":{"enum":["file","base-file","deleted-file","pr-body","pr-title"]},
    "base":{"type":"string","pattern":"^[0-9a-f]{40}$"},
    "line":{"type":"integer","minimum":1},"reason":{"type":"string","pattern":r"\S"}},"additionalProperties":False}}
findings=json.loads(Path(sys.argv[1]).read_text());Draft7Validator(schema).validate(findings)
repo,pr,head,deployment,attempt,input_id=sys.argv[2:]
def get(endpoint):
    p=subprocess.run(['bash','-c','gh api "$1"','_',f'repos/{repo}/'+endpoint],capture_output=True,text=True,timeout=125)
    if p.returncode:raise ValueError('finding target unreadable: '+endpoint)
    return json.loads(p.stdout)
validated=[]
for f in findings:
    target=f.get('target','file');line=f['line']
    if target in ('file','base-file','deleted-file'):
        raw=f.get('path','');path=PurePosixPath(raw)
        if (not path.parts or path.is_absolute() or raw!=str(path) or '..' in path.parts or
            any(ord(c)<32 or ord(c)==127 for c in raw) or '\\' in raw):raise ValueError('unsafe finding path')
        ref=head
        if target in ('base-file','deleted-file'):
            receipt=json.loads(Path(deployment).read_text())
            ref=f.get('base')
            if (not ref or receipt.get('attempt')!=attempt or receipt.get('head')!=head or
                    receipt.get('input_sha256')!=input_id or receipt.get('base')!=ref):
                raise ValueError('base-side finding is not bound to the dispatched snapshot')
            diff=get('compare/'+ref+'...'+head)
            changes=[item for item in diff.get('files',[]) if raw in (item.get('filename'),item.get('previous_filename'))]
            if len(changes)!=1 or (target=='deleted-file' and changes[0].get('status')!='removed'):
                raise ValueError('base-side target is not in the exact diff')
        item=get('contents/'+quote(raw,safe='/')+'?ref='+ref)
        if item.get('type')!='file' or item.get('path')!=raw or item.get('encoding')!='base64':raise ValueError('finding target is not a readable file')
        data=base64.b64decode(''.join(item['content'].split()),validate=True)
        # Binary asset findings use line 1; text targets require a real source line.
        limit=1 if b'\x00' in data else max(1,len(data.splitlines()))
        if not 1<=line<=limit:raise ValueError('finding source line is outside exact-head file')
        location=raw+':'+str(line)+((' (base '+ref+')') if ref!=head else '')
    else:
        item=get('pulls/'+pr)
        if item.get('head',{}).get('sha')!=head:raise ValueError('metadata target head moved')
        data=item.get('body' if target=='pr-body' else 'title')
        if not isinstance(data,str) or line>len(data.splitlines()):raise ValueError('invalid PR metadata line')
        location=target+':'+str(line)
    validated.append(location+': '+f['reason'])
print('\n'.join(validated))
FINDINGS
    ); then
      printf '%s malformed-review %s\n' "$n" "$C/results/$attempt.json" > "$S/ESCALATE-reviewinvalid-$n"
      log "unusable CHANGES #$n; reviewer infrastructure, result retained"
      continue
    fi
    { echo; echo "## AUTOREVIEW head $h job $t0 cursor $cursor"; echo "Collected $ts (cloud)"; echo "### Blocking findings"; printf '%s\n' "$blk"; echo "### Repair guidance"; printf '%s\n' "$rep"; } | save_review_guidance || { log "guidance publication failed #$n; verdict retained"; continue; }
    { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer, head $h:"; printf '%s\n' "$blk"; } | save_review_evidence || { log "evidence publication failed #$n; verdict retained"; continue; }
    python3 "$A/sup/primary_evidence.py" seal "$S/evidence-$n.md" "$n" "$h" "$attempt" || continue
    needs_fix "$n" || { log "needs-fix transition failed #$n; verdict retained"; continue; }
    one=$(printf '%s\n' "$blk" | grep -m1 -E '[A-Za-z]' | cut -c1-140)
    alog "AUTOREVIEW #$n ${h:0:8} CHANGES (cloud $sid) $one"
  else
    # deep review 2026-11-08: no verdict line for this head -> keep waiting (never mark the head done without a verdict)
    continue
  fi
  # The supervisor completes admission before proposals can enter an executable queue.
  publish_followups || { log "follow-up proposal publication failed #$n; verdict retained"; continue; }
  printf '%s\n' "$input_id" > "$AR/done/$n-$h" || continue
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
  _review_base=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq .base.sha) || continue
  [[ "$_review_base" =~ ^[0-9a-f]{40}$ ]] || continue
  jobmsg+=$'\n'"REVIEW BASE: $_review_base. For deleted or old-side findings use target=deleted-file or base-file and base=$_review_base. Use line=1 for an empty-file content finding."
  jobmsg+=$'\n\n'"Copy these exact identity lines into your NEW verdict comment:"$'\n'"REVIEW-ATTEMPT: $attempt"$'\n'"REVIEW-INPUT: $input_id"$'\n'"REVIEW-SESSION: $sid"
  mkdir -p "$S/review-deployments" || continue
  _receipt=$(mktemp "$C/deployments/.receipt.XXXXXX") || continue
  jq -n --argjson pr "$n" --arg attempt "$attempt" --arg session "$sid" --arg head "$h" --arg base "$_review_base" --arg input "$input_id" --arg policy "$_system_sha" --arg lessons "$_policy_sha" --argjson time "$now" \
    '{pr:$pr,attempt:$attempt,session:$session,head:$head,base:$base,input_sha256:$input,policy_sha256:$policy,lessons_sha256:$lessons,dispatched_at:$time}' > "$_receipt" &&
    mv -fT "$_receipt" "$C/deployments/$attempt.json" || { rm -f "$_receipt"; continue; }
  cp "$C/deployments/$attempt.json" "$S/review-deployments/$attempt.json" || continue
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
