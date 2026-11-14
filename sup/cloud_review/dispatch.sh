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
