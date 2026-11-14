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
