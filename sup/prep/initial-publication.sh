repair_create_pr() { # The central supervisor owns create and fresh accounting as one recoverable intent.
  [ "${BALOOT2_SHADOW:-1}" = 0 ] || return 1
  local request existing_pr=${1:-} operation=--create
  local -a existing_args=()
  if [ -n "$existing_pr" ]; then
    [[ "$existing_pr" =~ ^[1-9][0-9]*$ ]] || return 1
    operation=--resume-create; existing_args=("$existing_pr")
  fi
  request=$(mktemp "$W/.pr-creation-request.XXXXXX") || return 1
  printf '%s' "${TASK_LEASE_RECORD:-}" > "$request.lease" || return 1
  python3 - "$request.lease" .autopilot/task-packet.md .autopilot/pr-title.txt .autopilot/pr-body.md \
    "$R" "$(git branch --show-current)" "$(git rev-parse HEAD)" "$TASK_BASE_BRANCH" "${PRIO_LABEL:-}" > "$request" <<'PYCREATEINPUT'
import hashlib,json,shlex,sys
from pathlib import Path
lease=json.loads(Path(sys.argv[1]).read_bytes());packet=Path(sys.argv[2]).read_bytes()
if packet!=lease['packet'].encode():raise ValueError('creation packet differs from exact task custody')
identity=lease['identity'];labels=['autopilot','autopilot:preparing'];extra=shlex.split(sys.argv[9])
if len(extra)%2 or any(extra[n]!='--label' or extra[n+1] not in ('autopilot:priority','autopilot:hold') for n in range(0,len(extra),2)):
    raise ValueError('unexpected initial publication label option')
labels.extend(extra[1::2])
body=Path(sys.argv[4]).read_bytes().decode().rstrip('\n')+'\n\n---\nPrepared by the Codex autopilot. Stays a draft until it is its turn to merge.'
print(json.dumps(dict(task_code=lease['task_code'],task_generation=lease['generation'],
    packet_sha256=hashlib.sha256(packet).hexdigest(),host=lease['host'],pid=identity['pid'],
    boot=identity['boot'],created=identity['created'],repo=sys.argv[5],branch=sys.argv[6],head=sys.argv[7],base=sys.argv[8],
    title=Path(sys.argv[3]).read_bytes().decode().split('\n',1)[0],body=body,labels=labels)))
PYCREATEINPUT
  if [ "$?" != 0 ]; then rm -f "$request" "$request.lease"; return 1; fi
  local rc
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local remote="BALOOT2_SHADOW=0 python3 '${KW_S%/baloot-state}/sup/pr_lifecycle.py' '$operation' '$KW_S'"
    [ -z "$existing_pr" ] || remote+=" '$existing_pr'"
    task_effect "" create $KW_SSH "$remote" < "$request"; rc=$?
  else task_effect "" create python3 "$D/sup/pr_lifecycle.py" "$operation" "$S" "${existing_args[@]}" < "$request"; rc=$?; fi
  rm -f "$request" "$request.lease"
  return "$rc"
}
repair_creation_ready() { # A successful branch lookup cannot manufacture a fresh zero allowance.
  local pr=$1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "python3 '${KW_S%/baloot-state}/sup/pr_lifecycle.py' --repair-ready '$KW_S' '$pr'"
  else python3 "$D/sup/pr_lifecycle.py" --repair-ready "$S" "$pr"; fi
}

initial_pr_disposition() { # Own post-create disposition and any actual repair writers under one lease.
  local pr=$1 gate=$2 rc=0 release_blocked=0 name i
  [[ "$pr" =~ ^[1-9][0-9]*$ ]] || return 1
  # EXIT executes after function-local variables are unwound. Keep the actual
  # lease/accounting context visible to the existing EXIT cleanup; restore the
  # caller's exact values (including unset variables) only on a normal return.
  local -a context_names=(CLAIM_GENERATION _initial_disposition_pr REPAIR_ATTEMPT
    REPAIR_ATTEMPT_PR REPAIR_STEP REPAIR_WRITER_UNCERTAIN REPAIR_GUIDANCE_CAPTURE
    REPAIR_GUIDANCE_SHA REPAIR_GUIDANCE_FILE_SHA REPAIR_GUIDANCE_PATH FIX_REPO)
  local -a context_values=() context_set=()
  for name in "${context_names[@]}"; do
    if [[ -v $name ]]; then context_values+=("${!name}"); context_set+=(1)
    else context_values+=(""); context_set+=(0); fi
  done
  CLAIM_GENERATION=""; _initial_disposition_pr=$pr
  REPAIR_ATTEMPT=""; REPAIR_ATTEMPT_PR=""; REPAIR_STEP=0; REPAIR_WRITER_UNCERTAIN=1
  REPAIR_GUIDANCE_CAPTURE=""; REPAIR_GUIDANCE_SHA=""; REPAIR_GUIDANCE_FILE_SHA=""; REPAIR_GUIDANCE_PATH=""
  FIX_REPO="$W/repo"
  # Creation releases its bootstrap lease. Reacquire the actual negotiated
  # process/generation here; a busy, stopped or foreign claim is not reusable.
  if claim_pr "$pr"; then
    if ! claim_fence "$pr"; then rc=1; release_blocked=1
    elif [ "$gate" != 0 ]; then gate_failed "$pr" || rc=$?
    else mark_prepared "$pr" || rc=$?; fi
    # Metadata/review alone has no attempt. Complete under this exact lease.
    repair_round_complete || { rc=1; release_blocked=1; }
    # Initial publication recorded this local working projection before the
    # PR claim existed. Retire only that unclaimed exact Task-owner image
    # before release; cleanup failure keeps the claim for reconciliation.
    if [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ]; then
      task_lease projection-working-cleanup "$pr" "$$" "" >/dev/null || { rc=1; release_blocked=1; }
    fi
    # This bounded handoff propagates uncertain release instead of masking it.
    # A failed GitHub disposition still permits release after exact local
    # completion and projection cleanup. Keep its error in rc, but don't strand
    # a safe lease merely because the label/comment publication failed.
    if [ "$release_blocked" = 0 ] && [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      $KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' release '$pr' sknana '$$' '$CLAIM_GENERATION'" || rc=1
    elif [ "$release_blocked" = 0 ]; then
      # The release census sees every process cwd. Keep its short-lived Bash
      # wrapper outside this admitted run; its command path is the independently
      # pinned Task code origin, and this Task controller remains GO-authenticated.
      local release_root run_root
      release_root=$(cd "$(task_code_root)" && pwd -P) || rc=1
      run_root=$(cd "$W" && pwd -P) || rc=1
      if [ "$release_root/" == "$run_root/"* ]; then rc=1
      elif [ -n "$release_root" ] && [ -n "$run_root" ]; then
        ( cd "$S" && bash "$release_root/sup/claim.sh" release "$pr" khalidWorks "$$" "$CLAIM_GENERATION" ) || rc=1
      else rc=1
      fi
    fi
  else rc=$?; fi
  for ((i=0; i<${#context_names[@]}; i++)); do
    name=${context_names[i]}
    if [ "${context_set[i]}" = 1 ]; then printf -v "$name" '%s' "${context_values[i]}"
    else unset "$name"; fi
  done
  return "$rc"
}

initial_pr_matches() {
  local row head branch
  head=$(git rev-parse HEAD) && branch=$(git branch --show-current) || return 1
  row=$(gh pr view "$1" -R "$R" --json headRefOid,headRefName,baseRefName,state) || return 1
  python3 -c 'import json,sys;r=json.loads(sys.argv[1]);sys.exit(2 if r["state"] in ("CLOSED","MERGED") else not(r["headRefOid"]==sys.argv[2] and r["headRefName"]==sys.argv[3] and r["baseRefName"]==sys.argv[4] and r["state"]=="OPEN"))' "$row" "$head" "$branch" "$TASK_BASE_BRANCH"
}
initial_publish() {
[ -z "${INITIAL_JOB:-}" ] || task_lease initial-start "$PLAN_NEXT" || return 1
local _initial_stage=commit _initial_rc
  # Keep handoff variables (including newpr) in this shell for the EXIT custody
  # trap, while reconciling every early return through the durable job result.
  _initial_attempt() {
git add -A
for try in 1 2 3; do
  git diff --cached --quiet && break
  git commit -q -m "$(head -1 .autopilot/pr-title.txt)" > .autopilot/hook-failure.log 2>&1 && break
  # Supervisor 2026-11-03 (root fix, ADD-LISTING-AL1B lost 00:50Z): the shared roadmap-wip.patch was offered to whatever task the slot took NEXT
  # (00-j2), which ignored it, so the priority task and its work vanished. A PRIORITY task now goes back to the queue WITH its own patch.
  if [ "$try" = 3 ]; then
    [ -z "${INITIAL_JOB:-}" ] || { log "initial commit retry retained in $INITIAL_JOB"; return 0; }
    PRIO_SRC=${PRIO_TAKEN:-$PRIO_FILE}
    if [ -n "$PRIO_SRC" ] && [ -s "$PRIO_SRC" ]; then
      rq=$(packet_control "$PRIO_SRC" | sed -n 's/^REQUEUED: *\([0-9]*\).*/\1/p' | head -1); rq=${rq:-0}
      wp="$S/wip-$(date -u +%m%d%H%M%S)-s$SLOT.patch"; git diff --cached > "$wp"
      if [ "${rq:-0}" -lt 2 ]; then
        { head -1 "$PRIO_SRC"; echo "REQUEUED: $((rq + 1))"; tail -n +2 "$PRIO_SRC" | grep -v '^REQUEUED:\|^PREVIOUS-ATTEMPT-PATCH:'; echo "PREVIOUS-ATTEMPT-PATCH: $wp"; echo "PREVIOUS_PATCH_SHA256: $(sha256sum "$wp" | cut -d' ' -f1)"; } | queue_publish "$(rq_dir "${PRIO_SRC:-$PRIO_FILE}")/00-requeued-$(date -u +%m%d%H%M%S)-s$SLOT.md"
        log "commit hooks still failing; priority task re-queued (attempt $((rq + 1)) of 2) with its patch $wp"; return 0
      fi
      log "commit hooks still failing; priority task NOT re-queued (2 attempts used); work kept in $wp"; return 0
    fi
    _wp="$S/wip-commit-rejected-$(date -u +%m%d%H%M%S)-s$SLOT.patch"
    git diff --cached --binary > "$_wp"
    printf 'commit hooks exhausted; run %s; branch %s; task %s; retained patch %s\n' "$W" "$(git branch --show-current)" "${LA_TC:-unknown}" "$_wp" > "$S/ESCALATE-commit-rejected-s$SLOT"
    log "commit hooks still failing; supervisor recovery required: $_wp"; return 1
  fi
  # AGENTS.md section 0 needs a clean worktree, so park the work in a LOCAL-ONLY commit while Codex fixes the hook
  # findings; it is undone right after, and the real commit below always runs the hooks. Nothing unhooked is pushed.
  git commit -q --no-verify -m "autopilot local parking commit (never pushed)"
  # main moves during long tasks; AGENTS section 0 then refuses the hook fix. The parking commit is local-only and the
  # only commit on this fresh branch, so replay it onto the latest main (abort and keep it as is on any conflict).
  git fetch -q origin main && { git rebase -q origin/main >/dev/null 2>&1 || {
    git rebase --abort >/dev/null 2>&1
    # Supervisor 2026-11-05 (root fix, SAR-SYMBOL-001 x2 and NUMBER-DATE-FORMAT-RULES-001 lost their hook-fix rounds): on a busy day the replay
    # conflicted, the branch stayed on the old main, and Codex's AGENTS Git check then refused to fix anything. Move the work onto the latest
    # main anyway (stash, reset to origin/main, pop); leftover conflict markers become part of the hook fix below.
    git reset -q --soft HEAD~1 && git stash -q && git reset -q --hard origin/main && { git stash pop -q >/dev/null 2>&1 || true; }
    git add -A; git commit -q --no-verify -m "autopilot local parking commit (never pushed)"
    log "parking commit moved onto the latest origin/main; conflict markers (if any) left for the hook fix"
  }; }
  printf 'The last local commit "autopilot local parking commit" holds your work, already based on the latest origin/main. The repository commit hooks rejected it; output in .autopilot/hook-failure.log. Some files may contain git conflict markers from replaying the work onto the latest main: resolve them keeping the intent of both sides, and regenerate generated files with the repository generators instead of hand-merging them. Fix every finding in the working tree properly (never bypass hooks, never disable lint rules). Do not commit.\n' > "$W/hook-fix.md"
  ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/hook-fix.md" "$W/hook-fix-$try.out"
  git reset -q --soft HEAD~1; git add -A
done
_initial_stage=gate
git fetch -q origin main; prep_gate_and_fix; gate=$?
if [ "$gate" != 0 ]; then
  _blocked=$(mktemp -d "$S/gate-blocked-slot$SLOT.XXXXXX") || return 1
  git diff --binary origin/main > "$_blocked/work.patch"
  cp "$W/gate.log" "$_blocked/gate.log"
  [ ! -s "${PRIO_TAKEN:-${PRIO_FILE:-/nonexistent}}" ] || cp "${PRIO_TAKEN:-$PRIO_FILE}" "$_blocked/packet.md"
  log "new-task gate failed; no push or PR; retained $_blocked for recovery"
  return 1
fi
# Supervisor 2026-11-03 (root fix): the pre-push hook (lefthook server-typecheck etc.) rejected finished work twice on
# 2026-11-02 (LISTING-S3-MODERATION 22:04Z, PUSH slices 2-3 22:36Z); the error was not logged and the priority task was
# consumed, so whole tasks were silently lost. Now: log the hook output, let Codex fix the findings once (hooks always run,
# nothing bypassed), retry; if it still fails, put the priority task back in the queue (same 2-requeue cap as above).
_initial_stage=push
push_ok=0
for ptry in 1 2; do
  if pe=$(gpush -q -u origin HEAD 2>&1); then push_ok=1; break; fi
  printf '%s\n' "$pe" | sed 's/\x1b\[[0-9;]*m//g' | tail -120 > .autopilot/push-hook-failure.log
  log "push failed (try $ptry of 2): $(grep -E 'error|fail|🥊' .autopilot/push-hook-failure.log | tr '\n' ' ' | head -c 300)"
  [ "$ptry" = 2 ] && break
  git fetch -q origin main
  printf 'git push of this branch was rejected by the repository pre-push hooks; their output is in .autopilot/push-hook-failure.log. Fix every finding properly in the working tree (root cause; never bypass hooks, never disable lint/type rules, never skip or weaken tests). Run heavy checks only through bash /home/khalid/work/baloot-autopilot3/heavy.sh <cmd>. Do not commit.\n' > "$W/push-fix.md"
  ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/push-fix.md" "$W/push-fix-$ptry.out"
  commit_repair "fix: address pre-push hook findings" || return 0
done
if [ "$push_ok" != 1 ]; then
  [ -z "${INITIAL_JOB:-}" ] || { log "initial push retry retained in $INITIAL_JOB"; return 0; }
  PRIO_SRC=${PRIO_TAKEN:-$PRIO_FILE}
  if [ -n "$PRIO_SRC" ] && [ -s "$PRIO_SRC" ]; then
    rq=$(packet_control "$PRIO_SRC" | sed -n 's/^REQUEUED: *\([0-9]*\).*/\1/p' | head -1); rq=${rq:-0}
    if [ "${rq:-0}" -lt 2 ]; then
      _wp="$S/wip-push-rejected-$(date -u +%m%d%H%M%S)-s$SLOT.patch"; git diff --binary origin/main..HEAD > "$_wp" 2>/dev/null
      _rq_dest="$(rq_dir "$PRIO_SRC")/00-requeued-$(date -u +%m%d%H%M%S)-s$SLOT.md"
      { head -1 "$PRIO_SRC"; echo "REQUEUED: $((rq + 1))"; tail -n +2 "$PRIO_SRC" | grep -v '^REQUEUED:\|^PREVIOUS-ATTEMPT-PATCH:'; echo "PREVIOUS-ATTEMPT-PATCH: $_wp"; echo "PREVIOUS_PATCH_SHA256: $(sha256sum "$_wp" | cut -d' ' -f1)"; } | queue_publish "$_rq_dest" || return 1
      log "push still rejected; priority task re-queued (attempt $((rq + 1)) of 2); work saved in $_wp"
      return 0
    fi
  fi
  # deep review 2026-11-08: keep the work outside the run directory and escalate (run dirs are cleaned)
  _wp="$S/wip-push-rejected-$(date -u +%m%d%H%M%S)-s$SLOT.patch"; git diff origin/main..HEAD > "$_wp" 2>/dev/null
  [ -n "${PRIO_SRC:-}" ] && [ -s "$PRIO_SRC" ] && { cp "$PRIO_SRC" "$S/ESCALATE-notask-$(date -u +%m%d%H%M%S)-s$SLOT"; echo "PREVIOUS-ATTEMPT-PATCH: $_wp"; echo "PREVIOUS_PATCH_SHA256: $(sha256sum "$_wp" | cut -d' ' -f1)" >> "$S/ESCALATE-notask-$(date -u +%m%d%H%M%S)-s$SLOT"; }
  log "push still rejected; work saved in $_wp; escalated to supervisor"; return 0
fi
# Lesson 209: the PR body repeats the pilot-archived admission (the PR comment carries the full ordering proof).
if [ -n "${LA_SHA:-}" ] && [ -s "$W/libadmit-A.md" ] && ! grep -qF '## LIBRARY_ADMISSION (pilot-archived before implementation)' .autopilot/pr-body.md; then
  { printf '\n## LIBRARY_ADMISSION (pilot-archived before implementation)\nTask code `%s`; sha256 `%s`; archived %s UTC by the pilot after phase A and before any code (lesson 209). Ordering proof: the PR comment of the same title.\n\n````text\n' "$LA_TC" "$LA_SHA" "$LA_AT"
    head -c 20000 "$W/libadmit-A.md"; printf '\n````\n'; [ -n "${LA_NOTE:-}" ] && printf '\n%s\n' "$LA_NOTE"; } >> .autopilot/pr-body.md
fi
_initial_stage=author-selfcheck
[ -z "${PLAN_NEXT:-}" ] || python3 "$D/sup/ensure-plan-token.py" "$PLAN_NEXT" .autopilot/pr-title.txt .autopilot/pr-body.md || { log "admitted plan token mismatch; PR not opened"; return 0; }
author_selfcheck "" || return 0
[ -z "${PLAN_NEXT:-}" ] || task_effect "" admission python3 "$D/sup/ensure-plan-token.py" --agreement-dispatch prepare-body "$S" "$PLAN_NEXT" .autopilot/task-packet.md .autopilot/pr-body.md || { log "plan admission provenance refused; PR not opened"; return 1; }
# The final body check may repair code. Publish and verify that final HEAD too.
gpush -q -u origin HEAD || return 0
_initial_stage=PR-create
url=""
for try in 1 2 3; do
  url=$(gh pr list -R "$R" --head "$(git branch --show-current)" --state all --json url --jq '.[0].url // empty') || return 0
  [ -z "$url" ] || break
  url=$(repair_create_pr 2> "$W/pr-create.err") || {
    log "PR creation/accounting unresolved; retained for exact receipt recovery or reviewed adoption"; return 1;
  }
  [ -n "${url##*/}" ] && [ "${url##*/}" -eq "${url##*/}" ] 2>/dev/null && break
  # A PR may exist although the call reported an error: look it up by branch before retrying.
  url=$(gh pr list -R "$R" --head "$(git branch --show-current)" --state open --json url --jq '.[0].url // empty')
  [ -n "$url" ] && break
  # Lesson 175 (FLAKY-FIX-1 orphaned at 11:20Z): an exhausted GraphQL budget fails all three quick retries; wait for the reset
  # (at most 20 min) so the finished, pushed work still gets its PR instead of becoming an orphan branch.
  if grep -qi 'rate limit' "$W/pr-create.err" 2>/dev/null; then
    _rs=$(command gh api rate_limit --jq '.resources.graphql.reset' 2>/dev/null || echo 0); _w=$(( ${_rs:-0} - $(date +%s) + 30 ))
    [ "$_w" -gt 1200 ] && _w=1200; [ "$_w" -lt 60 ] && _w=60
    log "PR creation hit the GraphQL rate limit; waiting ${_w}s for the reset before retry $((try + 1))"; sleep "$_w"
  else
    sleep $((try * 20))
  fi
done
if [ -z "$url" ]; then
  echo "$(date -u +%FT%TZ) $(git branch --show-current) $(head -1 .autopilot/pr-title.txt) :: $(head -c 300 "$W/pr-create.err" | tr '\n' ' ')" >> "$S/orphan-branches.md"
  log "PR creation failed 3 times for $(git branch --show-current); recorded in orphan-branches.md for the supervisor"; return 0
fi
# Reconcile the exact branch/head/base before binding custody, including lost responses.
_initial_stage=PR-branch-head-base-open-state-reconciliation
initial_pr_matches "$url"; _match=$?
if [ "$_match" != 0 ]; then
  if [ "$_match" = 2 ] && [ -n "${INITIAL_JOB:-}" ]; then
    task_lease initial-hold "$PLAN_NEXT" "closed or merged PR $url on retained branch $(git branch --show-current)" || return 1
  fi
  log "initial PR binding differs; retained for recovery"; return 1
fi
_initial_stage=custody-and-lock-binding
if ! repair_creation_ready "${url##*/}"; then
  # Branch lookup is not creation proof. Recover ONLY the exact successful
  # create receipt; missing/unknown/different intents cannot send another POST.
  local recovered_url
  recovered_url=$(repair_create_pr "${url##*/}" 2> "$W/pr-create.err") || {
    log "PR creation receipt recovery unresolved; no initial handoff"; return 1;
  }
  [ "$recovered_url" = "$url" ] && repair_creation_ready "${url##*/}" || {
    log "PR has no qualified matching creation/accounting receipt; no initial handoff"; return 1;
  }
fi
if [ -n "${PLAN_NEXT:-}" ]; then
  # Re-read the remote identity at the binding boundary. The durable receipt
  # comes from supervisor state, never from worker-editable handoff JSON.
  gh pr view "$url" -R "$R" --json number,headRefOid,headRefName,baseRefName,state,body > "$W/plan-pr-binding.json" || return 1
  _plan_body=$(task_effect "" admission python3 "$D/sup/ensure-plan-token.py" --agreement-dispatch prepare-recovery "$S" "$PLAN_NEXT" .autopilot/task-packet.md "$W/plan-pr-binding.json" \
    "$(git rev-parse HEAD)" "$(git branch --show-current)" "$TASK_BASE_BRANCH" "${url##*/}" "$W/plan-pr-recovery-body.md") || return 1
  if [ "$_plan_body" = repair ]; then
    # Preserve the remote author's prose, not the local regenerated draft.
    # Refuse an observed concurrent edit before writing the missing own block.
    gh pr view "$url" -R "$R" --json number,headRefOid,headRefName,baseRefName,state,body > "$W/plan-pr-binding-fresh.json" || return 1
    cmp -s "$W/plan-pr-binding.json" "$W/plan-pr-binding-fresh.json" || { log "remote PR changed before provenance repair; retained for retry"; return 1; }
    lease_publish gh pr edit "$url" -R "$R" --body-file "$W/plan-pr-recovery-body.md" || return 1
    gh pr view "$url" -R "$R" --json number,headRefOid,headRefName,baseRefName,state,body > "$W/plan-pr-binding.json" || return 1
  elif [ "$_plan_body" != current ]; then
    log "unknown provenance recovery state"; return 1
  fi
  task_effect "" admission python3 "$D/sup/ensure-plan-token.py" --agreement-dispatch bind "$S" "$PLAN_NEXT" .autopilot/task-packet.md "$W/plan-pr-binding.json" \
    "$(git rev-parse HEAD)" "$(git branch --show-current)" "$TASK_BASE_BRANCH" "${url##*/}" || { log "agreement admission binding failed; retained for recovery"; return 1; }
fi
newpr=${url##*/}; task_release || return 1; task_working "$newpr" || return 1
[ -z "${PLAN_NEXT:-}" ] || task_bind_locks "$PLAN_NEXT" "$newpr" || { log "lock binding failed for #$newpr; supervisor intervention required"; return 0; }
if [ -n "${LA_SHA:-}" ]; then  # lesson 209: map the PR to its admission record (fix rounds) and publish the record with the ordering proof
  _initial_stage=admission-publication
  printf '%s\n' "$LA_TC" > "$W/libadmit-pr" && la_put "$W/libadmit-pr" "by-pr/$newpr" || {
    log "INFRA: PR #$newpr admission mapping publication failed; no handoff"; return 0;
  }
  cp "$W/libadmit-A.md" "$W/libadmit-snap.md"
  la_publish "$newpr" "$LA_HEAD" "initial implementation (phase A before the first commit of the branch)" "${LA_NOTE:-}" || return 1
fi
log "opened draft ${url##*/}; pre-reviewing"; tg "🛠️ جهّز PR ${url##*/}: $(head -1 .autopilot/pr-title.txt)"
_initial_stage=preparation-handoff
initial_pr_disposition "$newpr" "$gate" || return 1
[ "$gate" = 0 ] || return 0
[ -z "${INITIAL_JOB:-}" ] || task_lease initial-done "$PLAN_NEXT" || return 1
  }
_initial_attempt; _initial_rc=$?
[ -z "${INITIAL_JOB:-}" ] || { task_lease initial-result "$PLAN_NEXT" "$_initial_rc" "$_initial_stage"; return $?; }
return "$_initial_rc"
}
