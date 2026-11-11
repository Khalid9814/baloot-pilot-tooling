#!/bin/bash
# Aqar CLOUD auto-review bridge (owner-approved 2026-11-06 «اعتمد»). Same candidate selection as baloot-autoreview.sh,
# but the heavy review runs in a pool of permanent Claude Code cloud sessions (autoreview/cloud/pool, one session id per line).
# Dispatch: claude -p "Claude review job ..." --cloud <sid> (fire-and-forget). Result: the reviewer posts ONE PR comment with
# `Claude review PASS at head <sha>` or `Claude review CHANGES REQUESTED at head <sha>`; this script polls it and does the local side effects
# (review.sh --mark | evidence + guidance + needs-fix label | follow-up queue items | aqar-log line).
# Switch back to local: echo local > autoreview/MODE.
set -uo pipefail
# Baloot port: shadow by default; BALOOT2_SHADOW=0 is the explicit live-write opt-in.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview; C=$AR/cloud; S=$A/baloot-state; R=Khalid9814/baloot-platform
mkdir -p "$AR/done" "$C/busy" "$C/deferred"
# Lesson 204 (owner 2026-11-10 «طبقه»): review-batch-<pr>-<head> markers (prep.sh, sup/review-batch.sh) older than 3 days are spent.
find "$S" -maxdepth 1 -name 'review-batch-*' -mmin +4320 -delete 2>/dev/null
LOG=$AR/autoreview.log
log(){ echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
alog(){ echo "$(date -u +%FT%TZ) $*" >> "$A/baloot-log.txt"; }
SHADOW_LOG=$A/baloot-log.txt; export SHADOW_LOG
. /home/khalid/work/baloot-autopilot3/sup/shadow.sh
exec 8> "$AR/.scan.lock"; flock -n 8 || exit 0
[ -e "$AR/PAUSE" ] && exit 0
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
now=$(date +%s)

# ---- 1. collect results for busy sessions ----
# Lesson 121 (#1647 stuck 6 h "waits for the auto-review PASS"): lesson 88 turned a PASS with open threads into CHANGES and marked the
# head done; the fix round only answered/resolved the threads (no new commit), so the same head was never reviewed again. A pending PASS
# is settled here: same head still open, zero unresolved threads -> the reviewer's PASS on this exact head is recorded.
for pp in "$C"/passpending-*; do
  [ -e "$pp" ] || continue
  _pn=$(basename "$pp" | cut -d- -f2); _ph=$(basename "$pp" | cut -d- -f3)
  _cur=$(gh api "repos/$R/pulls/$_pn" --jq '"\(.state) \(.head.sha)"' 2>/dev/null)
  [ -n "$_cur" ] || continue
  [ "$_cur" = "open $_ph" ] || { rm -f "$pp"; continue; }
  _ut=$(gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$_pn" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null)
  if [ "$_ut" = 0 ] && bash "$A/sup/review.sh" "$_pn" --mark >> "$LOG" 2>&1; then
    rm -f "$pp"; alog "AUTOREVIEW #$_pn ${_ph:0:8} PASS (pending PASS settled: threads now resolved, same head; lesson 121)"
  fi
done
for b in "$C"/busy/* "$C"/deferred/*; do
  [ -e "$b" ] || continue
  sid=$(basename "$b"); read -r n h t0 < "$b"
  # deep review 2026-11-08: paginate (PRs exceed 100 comments) and take only a comment with an exact VERDICT LINE for this head
  body=$(gh api --paginate --slurp "repos/$R/issues/$n/comments?per_page=100" 2>/dev/null | jq -r --arg h "$h" \
    '[.[][] | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))] | last | .body // empty' 2>/dev/null)
  if [ -z "$body" ]; then
    # head moved or PR closed -> free the session
    cur=$(gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null)
    if [ -n "$cur" ] && [ "$cur" != "open $h" ]; then log "cloud #$n ${h:0:8} stale ($cur); freeing $sid"; rm -f "$b"; touch "$AR/done/$n-$h"; continue; fi
    if [ $((now - t0)) -gt 4500 ]; then
      # deep review 2026-11-08: at most 3 attempts per head, then stop and alert instead of re-dispatching forever
      a="$C/attempts-$n-$h"; echo x >> "$a"; rm -f "$b"
      if [ "$(wc -l < "$a")" -ge 3 ]; then touch "$AR/done/$n-$h"; alog "AUTOREVIEW #$n ${h:0:8} TIMEOUT x3 (cloud); supervisor needed"; printf '%s review-timeout\n' "$n" > "$S/ESCALATE-reviewtimeout-$n"
      else log "cloud #$n ${h:0:8} timeout on $sid; will re-dispatch (attempt $(wc -l < "$a"))"; fi
    fi
    continue
  fi
  # A result may arrive after closure or a replacement push. Validate every
  # result, including CHANGES and non-batch jobs, before any PR side effect.
  cur=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$n" --jq '"\(.state) \(.head.sha)"' 2>/dev/null)
  [ -n "$cur" ] || continue
  if [ "$cur" != "open $h" ]; then
    log "cloud #$n ${h:0:8} verdict superseded ($cur); freeing $sid"
    rm -f "$b"; touch "$AR/done/$n-$h"; continue
  fi
  v=$(printf '%s\n' "$body" | grep -m1 -oE "^Claude review (PASS|CHANGES REQUESTED) at head $h" | awk '{print ($3=="PASS") ? "PASS" : "CHANGES"}')
  ts=$(date -u +%FT%TZ)
  if [ -n "${DRYRUN:-}" ]; then log "DRYRUN cloud #$n ${h:0:8} verdict=${v:-none} sid=$sid"; printf '%s\n' "$body" > "$C/dryrun-$n-${h:0:8}.md"; rm -f "$b"; continue; fi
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
      case "$b" in "$C"/deferred/*) ;; *) mv -f "$b" "$C/deferred/$n-$h"; log "cloud #$n ${h:0:8} PASS held: Codex bot not complete on this head (lesson 210); $sid freed";; esac
      continue
    fi
    # Lesson 88 (Aqar item 11): a PASS while review threads are unresolved is not a PASS (fail closed on API error).
    ut=$(gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$n" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null)
    if [ -z "$ut" ]; then log "cloud #$n ${h:0:8} PASS but threads unreadable; will retry"; continue; fi
    if [ "$ut" != 0 ]; then
      { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer gave PASS on $h but $ut review thread(s) are unresolved. Answer each with evidence and resolve it, or fix it."; } > "$S/evidence-$n.md"
      gh pr edit "$n" -R $R --remove-label autopilot:prepared --add-label autopilot:needs-fix >/dev/null 2>&1
      echo "$sid" > "$C/passpending-$n-$h"  # lesson 121: the PASS stands once the threads are resolved on this same head
      rm -f "$b"; touch "$AR/done/$n-$h"; alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads; PASS pending)"; continue
    fi
    # deep review 2026-11-08: a failed mark must not be lost (keep the busy file; the next scan collects it again)
    if ! bash "$A/sup/review.sh" "$n" --mark >> "$LOG" 2>&1; then log "mark failed #$n ${h:0:8}; will retry"; continue; fi
    alog "AUTOREVIEW #$n ${h:0:8} PASS (cloud $sid)"
  elif [ "$v" = CHANGES ]; then
    blk=$(printf '%s\n' "$body" | awk '/^## Blocking findings/{f=1;next} /^## /{f=0} f')
    rep=$(printf '%s\n' "$body" | awk '/^## Repair guidance/{f=1;next} /^## /{f=0} f')
    { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer, head $h:"; printf '%s\n' "$blk"; } > "$S/evidence-$n.md"
    { echo; echo "## AUTOREVIEW $ts head ${h:0:8} (cloud)"; echo "### Blocking findings"; printf '%s\n' "$blk"; echo "### Repair guidance"; printf '%s\n' "$rep"; } >> "$S/guidance-$n.md"
    gh pr edit "$n" -R $R --remove-label autopilot:prepared --add-label autopilot:needs-fix >/dev/null 2>&1
    one=$(printf '%s\n' "$blk" | grep -m1 -E '[A-Za-z]' | cut -c1-140)
    alog "AUTOREVIEW #$n ${h:0:8} CHANGES (cloud $sid) $one"
  else
    # deep review 2026-11-08: no verdict line for this head -> keep waiting (never mark the head done without a verdict)
    continue
  fi
  # follow-up items deferred by the reviewer (owner rule P2 after 3+ rounds)
  # Lesson 107 (Aqar transfer item 9): a follow-up's identity is its GitHub review THREAD ID (PRRT_...), recorded once in
  # baloot-state/followup-registry.tsv (key, source PR, file, time); a registered thread or an already queued/taken/done title is never queued again.
  _fq=$(mktemp -d)
  printf '%s\n' "$body" | awk -v n="$n" -v q="$_fq" '
    /^## FOLLOWUP /{slug=$3; gsub(/[^a-z0-9-]/,"",slug); f=q "/02-followup-pr" n "-" slug ".md"; print "# FOLLOWUP from cloud review of PR #" n ": " slug > f; print "GATE-MERGED: " n >> f; next}
    /^## /{f=""} f!=""{print >> f}'
  for _nf in "$_fq"/*.md; do
    [ -e "$_nf" ] || continue
    _tid=$(grep -m1 -oE 'PRRT_[A-Za-z0-9_-]+' "$_nf"); _th=$(head -1 "$_nf" | sed 's/^# FOLLOWUP from cloud review of PR #[0-9]*: //')
    _key=${_tid:-"#$n $_th"}
    if cut -f1 "$S/followup-registry.tsv" 2>/dev/null | grep -qxF "$_key"; then alog "FOLLOWUP for #$n dropped: already registered ($_key)"; continue; fi
    if grep -lsF "FOLLOWUP from cloud review of PR #$n: $_th" "$S"/priority-queue/*.md "$S"/priority-task.* "$S"/dedicated-queue/*.md 2>/dev/null | grep -q .; then
      alog "FOLLOWUP for #$n dropped as duplicate ($_th already queued/taken)"; continue
    fi
    printf '%s\t%s\t%s\t%s\n' "$_key" "$n" "$(basename "$_nf")" "$(date -u +%FT%TZ)" >> "$S/followup-registry.tsv"
    [ -e "$S/priority-queue/$(basename "$_nf")" ] && { alog "FOLLOWUP $(basename "$_nf") already queued; kept existing"; continue; }
    mv "$_nf" "$S/priority-queue/"
  done
  rm -rf "$_fq"
  touch "$AR/done/$n-$h"; rm -f "$b"
  log "done review #$n ${h:0:8} cloud=$sid VERDICT ${v:-NO-VERDICT}"
done

# ---- 2. dispatch new jobs to free sessions ----
free=$(grep -vE '^\s*(#|$)' "$C/pool" 2>/dev/null | while read -r sid _; do [ -e "$C/busy/$sid" ] || echo "$sid"; done)
[ -n "$free" ] || exit 0
[ -n "${NODISPATCH:-}" ] && exit 0
slot=$(awk '{print $1}' "$S/current" 2>/dev/null || true)
rows=$(gh pr list -R $R --state open --limit 60 --json number,headRefOid,labels \
  --jq '.[]|"\(.number) \(.headRefOid) \([.labels[].name]|join(","))"' 2>/dev/null) || exit 0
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
  # Re-fetch and re-mark legacy or edited evidence before any dispatch shortcut.
  # A three-column row or a completed cloud job never substitutes for this check.
  if bash "$A/sup/review.sh" "$n" --check > /dev/null 2>&1; then continue; fi
  if bash "$A/sup/review.sh" "$n" --mark > /dev/null 2>&1; then
    log "re-marked fetched PASS #$n ${h:0:8}"
    continue
  fi
  [ -e "$AR/done/$n-$h" ] && continue
  [ -e "$C/deferred/$n-$h" ] && continue   # lesson 204: its verdict is in, waiting to be applied
  [ -e "$AR/run-$n-$h.lock" ] && continue   # a local review of this head is still running (switch-over)
  grep -lqs "^$n $h " "$C"/busy/* 2>/dev/null && continue
  rounds=$(grep -ac "fixing PR #$n " "$A/baloot-log.txt")
  # Owner 2026-11-08 («اي مشكلة تصير للوكلاء ... لازم نعكسها بالقواعد»): the cloud reviewers' system prompt is fixed at session
  # creation, so every job carries the CURRENT standing lessons; the reviewer enforces them as review criteria (a violation is a finding).
  # Owner 2026-11-11 DAILY-POLISH P1: the job carries a DIGEST of the lessons (number + first 220 characters each, sup/lessons-digest.py,
  # rebuilt here every run) instead of the full ~140 KB file; the reviewer asks the supervisor for any full text. If no digest can be
  # read, the full file is sent as before (fail safe, never an empty lesson block).
  /usr/bin/python3 "$A/sup/lessons-digest.py" "$A/rules/standing-lessons.md" "$A/rules/standing-lessons.digest.md" > /dev/null 2>&1 \
    || log "lessons digest not rebuilt (using the previous digest or the full lessons)"
  _lessons=$(cat "$A/rules/standing-lessons.digest.md" 2>/dev/null)
  _lhead="STANDING LESSONS DIGEST (supervisor, current; each line = a lesson number + its first 220 characters; enforce them as review criteria, a violation is a finding). The full text of any lesson is kept in the repo-independent pilot (baloot-autopilot3/rules/standing-lessons.md, not in the PR repository); the supervisor will provide it on request: name the lesson number you need."
  [ -n "$_lessons" ] || { _lessons=$(cat "$A/rules/standing-lessons.md" 2>/dev/null); _lhead="STANDING LESSONS (supervisor, current; enforce as review criteria, a violation is a finding):"; }
  jobmsg=$(printf 'Claude review job pr=%s sha=%s rounds=%s\n\nMANDATORY GATES: scope, size, required checks, CI consumer coverage, freshness, safety and governance always block, including when first found in a later review; convergence never demotes them.\n\nFOLLOWUP RULE (lesson 107): every "## FOLLOWUP <slug>" block you write MUST contain a line "THREAD-ID: <the GitHub review thread id PRRT_...>" it defers, and after deferring leave the thread OPEN and visible; acceptance requires both agents on the exact head. Resolve only after verifying an implemented fix.\n\n%s\n%s\n' \
    "$n" "$h" "$rounds" "$_lhead" "$_lessons")
  # Lesson 282: the job message embeds the standing lessons (133 KB > Linux MAX_ARG_STRLEN 128 KiB), so passing it as one argv
  # element failed with E2BIG ("Argument list too long") and no cloud review was dispatched for hours. Feed it on stdin instead.
  if printf '%s' "$jobmsg" | claude -p --cloud "$sid" >> "$C/dispatch.log" 2>&1; then
    echo "$n $h $now" > "$C/busy/$sid"
    log "launch review #$n ${h:0:8} cloud=$sid rounds=$rounds"
    free=$(printf '%s\n' "$free" | grep -vx "$sid")
  else
    log "dispatch to $sid failed for #$n ${h:0:8}"
  fi
done <<< "$ordered"
