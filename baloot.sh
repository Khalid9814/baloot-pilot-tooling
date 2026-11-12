#!/bin/bash
source /home/khalid/work/baloot-autopilot3/sup/patch-id.sh
# Supervisor 2026-11-04 (ROOT FIX): bash reads a running script from disk as it executes, so ANY in-place edit of this
# file while a slot runs it shifts the bytes under it (slot 6 died with a syntax error at 08:43Z right after its gate passed,
# and the finished CI-NIGHTLY-SECURITY task was lost before push). Every run now executes a private, immutable snapshot.
if [ -z "${BALOOT_SNAPSHOT:-}" ]; then
  find /tmp -maxdepth 1 -name 'baloot-snap-*' -mmin +1440 -delete 2>/dev/null
  _snap=$(mktemp /tmp/baloot-snap-XXXXXX.sh) && cp "$0" "$_snap" && BALOOT_SNAPSHOT="$_snap" exec bash "$_snap" "$@"
  echo "snapshot guard failed; refusing to run the live file" >&2; exit 1
fi
# Lesson 174 (GraphQL budget exhausted twice on 2026-11-10, cause unattributable): every gh call from the pilot (this script and
# the bash children it starts, via export -f) is counted in baloot-state/gh-calls.log as "epoch host caller sub1 sub2", so the
# budget can be attributed and reduced with evidence. Logging only; the call itself is unchanged.
gh() { _gh_call "$@"; }
. /home/khalid/work/baloot-autopilot3/sup/ghwrap.sh
export -f gh; export GH_ROLE=${GH_ROLE:-merge}; export GH_NOCACHE=1  # lesson 177: merge decisions always read fresh
# Aqar autopilot on Khalid9814/baloot-platform: Codex picks the next roadmap item, implements it, opens a PR,
# fixes failing checks (never closes its PR), reviews, and merges when every required check is green. Stops after GOAL merges.
# Codex runs on the local ChatGPT login (subscription). One PR at a time. Called by a systemd user timer.
set -uo pipefail
# Baloot port: shadow by default; BALOOT2_SHADOW=0 is the explicit live-write opt-in.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
R=Khalid9814/baloot-platform
D=/home/khalid/work/baloot-autopilot3
S=$D/baloot-state            # state: current, merged count, attempts
# Supervisor 2026-11-08 (root fix, #1659): Baloot tests need the Flutter/Dart SDK (186 *_test.dart, Analyzer AST verifiers);
# it is installed per host but was not on the slot PATH. Export it when present (sknana has its own path, skipped if absent).
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
for _fr in "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; export PATH="$_fr/bin:$_fr/bin/cache/dart-sdk/bin:$PATH"; break; }
done
mkdir -p "$S" "$D/baloot-runs"
# Disk hygiene (owner 2026-10-23): every 30 min drop the clones of finished runs (their logs stay).
if [ -z "$(find "$S/.last-clean" -mmin -30 2>/dev/null)" ]; then touch "$S/.last-clean"; systemd-run --user --collect --unit="baloot-clean-runs-$(date +%s)" bash "$D/clean-runs.sh" > /dev/null 2>&1 || true; fi
LOG=$D/baloot-log.txt
GOAL=1000
MAX_FIX=4
# Owner 2026-10-23: reviews (merge-slot review, review-thread checks) use Sol; writing runs use Luna.
MODEL=gpt-6.1-terra  # OWNER 2026-11-03: sol stopped, terra for all reviews
WRITER_MODEL=gpt-6-luna
# Supervisor 2026-11-07 (root fix: the Aqar list never appears on Baloot, so #1676 waited forever on all-green CI).
# AGENTS: discover the required checks from the live ruleset of main every run; fail closed (wait) if it cannot be read.
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique' 2>/dev/null)
# deep review 2026-11-08: an error body (JSON or HTML) is not a ruleset; validate the shape, keep the fail-closed sentinel
echo "$REQUIRED" | jq -e 'type=="array" and length>0 and all(.[]; type=="string")' > /dev/null 2>&1 || REQUIRED='["__ruleset_unreadable__"]'
# Lesson 301 (2026-11-11 13:15-13:45Z): the P1-5 Git shim refused the pilot's own `git -c` clone options, so every clone failed (22x) and no slot could work. Disabled until the shim is qualified on real pilot flows (isolation is shadow; P1-5 matters only under enforce).
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh
# Root cause (2026-11-01): python runs inside run clones left scripts/__pycache__, which made readiness validators exit 1 in the merge-slot review.
export PYTHONDONTWRITEBYTECODE=1
log() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
SHADOW_LOG=$LOG; export SHADOW_LOG
. /home/khalid/work/baloot-autopilot3/sup/shadow.sh
. /home/khalid/work/baloot-autopilot3/threads.sh
. /home/khalid/work/baloot-autopilot3/premerge.sh
. /home/khalid/work/baloot-autopilot3/mergegate.sh
tg() { # optional Telegram; the owner fills ~/.config/baloot-autopilot/telegram.env himself
  local f=/home/khalid/.config/baloot-autopilot/telegram.env
  [ "${BALOOT_NOTIFY:-0}" = 1 ] && [ -r "$f" ] || return 0
  ( . "$f"; [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ] && \
    curl -sS -o /dev/null "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" --data-urlencode "text=Baloot: $1" )
}
# After every MAX_FIX failed rounds: the run stops and waits for the supervisor
# (Claude) to answer in $S/guidance.md. The next fix round must follow that guidance. Returns 0 = go fix now.
gate_fix() { # pr, kind(checks|review), evidence-file
  local fixes; fixes=$(cat "$S/fix" 2>/dev/null || echo 0)
  if [ -s "$S/guidance.md" ]; then
    cp "$S/guidance.md" "$W/repo/.autopilot/supervisor-guidance.md"
    mv "$S/guidance.md" "$S/guidance-used-$(date -u +%m%d%H%M).md"; rm -f "$S/ESCALATE"
    log "PR #$1 applying supervisor guidance"; return 0
  fi
  if [ -e "$S/ESCALATE" ]; then log "PR #$1 waiting for supervisor guidance"; return 1; fi
  if [ "$fixes" -gt 0 ] && [ $(( fixes % MAX_FIX )) -eq 0 ] && [ ! -e "$S/guided-$fixes" ]; then
    # No self-diagnosis: the supervisor analyses the raw evidence (CI logs, diff, attempt outputs in $W) independently.
    printf '%s %s %s\n' "$1" "$2" "$W" > "$S/ESCALATE"; touch "$S/guided-$fixes"
    log "PR #$1 escalated to supervisor after $fixes rounds"; tg "🧭 PR #$1 فشل $fixes مرات؛ المشرف يحلل السبب الجذري"
    return 1
  fi
  return 0
}
review_fix() { # uses globals pr, W, fixes; fixes the last review findings
  gate_fix "$pr" review "$W/review.out" || return 0
  echo $((fixes + 1)) > "$S/fix"; cp "$W/review.out" "$W/repo/.autopilot/review-findings.md"
  cd "$W/repo" || return 0
  printf 'Fix every finding in .autopilot/review-findings.md for PR #%s (rules: AGENTS.md). If .autopilot/supervisor-guidance.md exists, follow it first: it is the supervisor root-cause decision. Do not commit.\n' "$pr" > "$W/fix-review.md"
  CODEX_MODEL=$WRITER_MODEL codex_run "$W/repo" "$W/fix-review.md" "$W/fixrev-$fixes.out" workspace-write
  git add -A
  if git -c user.name="Baloot Autopilot (Codex)" -c user.email="200409231+Khalid9814@users.noreply.github.com" commit -q -m "fix: address autopilot review (round $((fixes + 1)))" && git push -q; then
    log "PR #$pr review fix pushed (round $((fixes + 1)))"
  else
    log "PR #$pr review fix round $((fixes + 1)) produced no commit/push"
  fi
}
# Supervisor 2026-11-08 (lesson 44): five pushes failed today on a network blip ("Could not resolve host", sknana DNS) and each
# threw away a whole round (hours of agent work). gpush retries ONLY network/transport errors with backoff (15,30,60,120,240 s);
# hook rejections, non-fast-forward and lease failures return at once with the same output, so their existing handling is unchanged.
gpush() {
  local out rc i d
  for i in 1 2 3 4 5 6; do
    out=$(git push "$@" 2>&1); rc=$?
    [ "$rc" = 0 ] && { [ -n "$out" ] && printf '%s\n' "$out"; return 0; }
    printf '%s' "$out" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' || break
    [ "$i" = 6 ] && break
    d=$(( 15 * (1 << (i - 1)) )); [ "$d" -gt 240 ] && d=240
    echo "$(date -u +%FT%TZ) [push] network error (attempt $i), retrying in ${d}s: $(printf '%s' "$out" | tr '\n' ' ' | head -c 160)" >> "${LOG:-/dev/null}"
    sleep "$d"
  done
  printf '%s\n' "$out"; return "$rc"
}

send_back() { # kind, evidence-file, mandatory judged sha: free the merge slot; a prep slot fixes it while the next prepared PR merges
  local ev="$S/evidence-$pr.md" _ghs hs
  [[ "${3:-}" =~ ^[0-9a-f]{40}$ ]] || { log "PR #$pr send-back refused: missing judged head"; return 2; }
  hs=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null) || { log "PR #$pr send-back deferred: head unreadable"; return 0; }
  [ "$hs" = "$3" ] || { log "PR #$pr head changed since judgment; send-back discarded"; return 0; }
  # Lesson 119 (owner: check githubstatus.com before blaming the PR): a checks failure while GitHub reports an outage is infrastructure.
  if [ "$1" = checks ] && _ghs=$(bash "$D/sup/gh-status.sh"); then
    { echo "# Why PR #$pr left the merge slot (checks-infra: GitHub outage, $(date -u +%FT%TZ))"; echo "githubstatus.com: $_ghs"; echo "NOT a code failure: make NO code change; the checks re-run after the outage."; echo; cat "$2" 2>/dev/null; } > "$ev"
    log "PR #$pr: checks failed during a GitHub outage ($_ghs); classified as infrastructure, not a fix round"
  else
  { echo "# Why PR #$pr left the merge slot ($1, $(date -u +%FT%TZ))"; cat "$2" 2>/dev/null; } > "$ev"
  fi
  gh pr ready "$pr" -R "$R" --undo > /dev/null 2>&1
  # Supervisor 2026-11-08 (owner: CI waste, ~20 full heavy suites/day with no merge): a sent-back head is never merged, so its
  # still-running workflow runs are pure cost. Cancel only active pull_request runs of THIS head sha; the fixed head re-runs everything.
  if [ -n "$hs" ]; then
    gh api "repos/$R/actions/runs?head_sha=$hs&event=pull_request&per_page=100" --jq ".workflow_runs[] | select(.status==\"in_progress\" or .status==\"queued\" or .status==\"waiting\" or .status==\"pending\") | .id" 2>/dev/null | \
      while read -r rid; do gh run cancel "$rid" -R "$R" > /dev/null 2>&1; done
    log "PR #$pr sent back: cancelled active CI runs on ${hs:0:8} (cost guard)"
  fi
  gh pr edit "$pr" -R "$R" --add-label autopilot:needs-fix > /dev/null
  rm -f "$S/current" "$S/fix" "$S/reviewed"
  log "PR #$pr sent back for fixing ($1); merge slot freed"
}
# Persist the exact authorized head before PUT; reconcile before observing main.
slot_merge_intent() { # pr, exact head
  python3 - "$S" "$1" "$2" <<'PY'
import json, os, re, sys, tempfile
from pathlib import Path
state,pr,head=sys.argv[1:]
if not re.fullmatch(r'[1-9][0-9]*',pr) or not re.fullmatch(r'[0-9a-f]{40}',head):
    raise ValueError('invalid merge intent')
root=Path(state);path=root/('slot-merge-intent-'+pr+'.json')
with tempfile.NamedTemporaryFile(mode='w',dir=root,prefix='.merge-intent-',delete=False) as f:
    json.dump(dict(pr=int(pr),head=head),f);f.flush();os.fsync(f.fileno());tmp=f.name
os.replace(tmp,path)
fd=os.open(root,os.O_DIRECTORY)
try:os.fsync(fd)
finally:os.close(fd)
PY
}
slot_merge_record() { # authoritative merge SHA, pr, intended head
  python3 - "$S" "$1" "$2" "$3" <<'PY'
import json, os, re, sys
from pathlib import Path
state,merged,pr,head=sys.argv[1:];root=Path(state)
if not re.fullmatch(r'[0-9a-f]{40}',merged):raise ValueError('invalid merged SHA')
intent=root/('slot-merge-intent-'+pr+'.json')
if json.loads(intent.read_text())!=dict(pr=int(pr),head=head):raise ValueError('merge intent mismatch')
with (root/'slot-merged-heads').open('a') as f:
    f.write(f'{merged} {pr} {head}\n');f.flush();os.fsync(f.fileno())
# A transient unreadable GitHub response may already have raised detection.
# Remove only this positively reconciled commit, retaining unrelated movement.
alert=root/'enforcement-outside-merges.json'
if alert.exists():
    data=json.loads(alert.read_text());data['commits']=[x for x in data['commits'] if x!=merged]
    if data['commits']:
        tmp=alert.with_suffix('.tmp');tmp.write_text(json.dumps(data)+'\n');os.replace(tmp,alert)
    else:alert.unlink()
intent.unlink()
PY
}
slot_merge_reconcile() { # optional pr; unknown transport is detection only
  local pending n head result merged deadline=$((SECONDS + 20))
  export -f gh  # bounded read child uses the same metered transport
  for pending in "$S"/slot-merge-intent-*.json; do
    [ -f "$pending" ] || continue
    [ "$SECONDS" -lt "$deadline" ] || { log "merge intent reconciliation budget reached; remaining observations deferred"; break; }
    n=$(jq -er '.pr | select(type=="number" and .>0 and floor==.)' "$pending") || { log "invalid merge intent $pending"; continue; }
    [ -z "${1:-}" ] || [ "$n" = "$1" ] || continue
    head=$(jq -er '.head | select(test("^[0-9a-f]{40}$"))' "$pending") || continue
    result=$(timeout -k 1 5 bash -c 'gh api "$1"' _ "repos/$R/pulls/$n" 2>/dev/null) || { log "merge intent #$n: GitHub observation unknown"; continue; }
    merged=$(printf '%s\n' "$result" | jq -er --arg head "$head" --argjson pr "$n" 'select(.number==$pr and .merged==true and .head.sha==$head) | .merge_commit_sha | select(test("^[0-9a-f]{40}$"))') || continue
    slot_merge_record "$merged" "$n" "$head" || log "merge intent #$n: journal reconciliation failed"
  done
  return 0
}

# Supervisor 2026-11-02 (Context7 replacement): local read-only docs MCP server for reviews too; same flags as prep.sh. $S/docs-mcp-off disables it.
DOCS_FLAGS=()
if [ -s /home/khalid/work/baloot-docs-mcp/store/documents.db ] && [ ! -e "$S/docs-mcp-off" ]; then
  DOCS_FLAGS=(-c 'mcp_servers.docs.command="/home/khalid/work/baloot-docs-mcp/node_modules/.bin/docs-mcp-server"'
    -c 'mcp_servers.docs.args=["mcp","--protocol","stdio","--quiet","--telemetry","false","--store-path","/home/khalid/work/baloot-docs-mcp/store"]'
    -c 'mcp_servers.docs.env={DOCS_MCP_READ_ONLY="true",DOCS_MCP_TELEMETRY="false"}'
    -c 'mcp_servers.docs.enabled_tools=["search_docs","read_page","list_pages","list_libraries","find_version"]'
    -c 'mcp_servers.docs.default_tools_approval_mode="approve"' -c 'mcp_servers.docs.startup_timeout_sec=60')
fi
codex_run() { # dir, prompt-file, out-file, sandbox, optional flow
  timeout 5400 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow "${5:-merge-slot}" --workspace "$W" --docs -- codex exec --skip-git-repo-check -m "${CODEX_MODEL:-$MODEL}" -c model_reasoning_effort=medium 9>&- \
    -c sandbox_workspace_write.network_access=true --add-dir "$W/gitdir" --add-dir "$HOME/.cache/baloot-gate-slots" "${DOCS_FLAGS[@]}" \
    -s "$4" -C "$1" -o "$3" - < <(cat "$2" "$D/rules/reuse-before-invent.md" "$D/rules/library-docs.md" "$D/rules/heavy-check-lock.md" "$D/rules/standing-lessons.md" $( [ -s "$S/ci-feedback-learned.md" ] && echo "$S/ci-feedback-learned.md" )) >> "$3.log" 2>&1
}

export VITEST_MAX_WORKERS=$(bash -c '. "$1" 2>/dev/null; echo "${VITEST_WORKERS:-4}"' _ "$S/load-level" 2>/dev/null || echo 4)  # shared load governor (supervisor 2026-10-30); the merge slot is never paused
exec 9> "$D/.baloot.lock"
flock -n 9 || exit 0
[ -e "$S/STOP" ] && { log "stopped (STOP file)"; exit 0; }
paused=$(gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length 2>/dev/null) || paused=unknown  # deep review: owner stop fails closed
[ "$paused" != 0 ] && { log "paused"; exit 0; }
merged=$(cat "$S/merged" 2>/dev/null || echo 0)
# Lesson 331 (2026-11-11 21:50Z): once the plan was installed (20:59Z), 'observe' re-checked the completion of #1723, merged
# before the plan existed, raised "missing/ambiguous task identity" every tick, and '|| exit 0' stopped EVERY merge tick for
# 50 min without an alert. Observation is detection, not a merge gate: a failure is logged and alerted (CRIT file read by the
# watchdog) and the tick continues; the per-candidate gates (candidate/merge) still fail closed.
slot_merge_reconcile
if ! python3 "$D/sup/merge_enforcement.py" observe --state "$S" >> "$D/baloot-log.txt" 2>&1; then
  log "merge_enforcement observe failed (detection only; merge gates still enforced) - CRIT observe-failed"
  printf '%s observe failed; see baloot-log.txt\n' "$(date -u +%FT%TZ)" > "$S/enforcement-observe-failed"
else rm -f "$S/enforcement-observe-failed"; fi

# Agreement production is detection/preparation only (lesson 331).
source "$D/sup/agreement-tick.sh" || log "agreement dispatch failed (advisory; tick continues)"

if [ -s "$S/current" ]; then
  read -r pr W < "$S/current"
  source "$D/sup/merge-slot-yield.sh"; merge_slot_yield || exit 0
  # Supervisor 2026-10-25: a hold label set while the PR is in the slot must free the slot (never merge a held PR).
  _held=$(gh pr view "$pr" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:hold") != null) or (index("autopilot:needs-fix") != null) or (index("autopilot:escalated") != null)' 2>/dev/null) || exit 0  # deep review: unreadable = wait
  if [ "$_held" != false ]; then
    rm -f "$S/current" "$S/fix" "$S/reviewed"; log "PR #$pr has autopilot:hold or needs-fix (supervisor); merge slot freed"; exit 0
  fi
  # Supervisor 2026-11-02 (root fix): an environment escalation older than 15 min is retried automatically instead of freezing the merge lane.
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE" && [ -n "$(find "$S/ESCALATE" -mmin +15 2>/dev/null)" ]; then log "PR #$pr environment escalation older than 15 min: clearing it and retrying"; rm -f "$S/ESCALATE"; fi
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE"; then log "PR #$pr waiting for supervisor (environment)"; exit 0; fi
  info=$(gh pr view "$pr" -R "$R" --json state,headRefOid,statusCheckRollup,mergeable) || { log "gh view failed"; exit 0; }
  state=$(echo "$info" | jq -r .state)
  if [ "$state" = MERGED ]; then
    merged=$((merged + 1)); echo "$merged" > "$S/merged"; rm -f "$S/current" "$S/fix" "$S/reviewed"
    log "PR #$pr merged ($merged/$GOAL)"; tg "✅ اندمج PR #$pr ($merged/$GOAL)"
    # Owner 2026-10-23: keep the Issue #1476 tracker current after every merge (async; log: tracker.log).
    systemd-run --user --collect --unit="baloot-tracker-$pr-$(date +%s)" bash "$D/tracker-merge.sh" "$pr" > /dev/null 2>&1 || true
    [ "$merged" -ge "$GOAL" ] && { touch "$S/STOP"; tg "🏁 اكتملت التجربة: $GOAL PRs اندمجت"; }
    exit 0
  fi
  if [ "$state" = CLOSED ]; then rm -f "$S/current" "$S/fix" "$S/reviewed"; log "PR #$pr closed"; exit 0; fi
  mstate=$(gh pr view "$pr" -R "$R" --json mergeStateStatus,mergeable --jq 'if .mergeable == "CONFLICTING" then "DIRTY" else .mergeStateStatus end')
  hbr=$(gh pr view "$pr" -R "$R" --json headRefName --jq .headRefName)
  behind=$(gh api "repos/$R/compare/main...$hbr" --jq .behind_by 2>/dev/null) && [[ $behind =~ ^[0-9]+$ ]] || behind=1  # deep review: error bodies land on stdout
  [ "$mstate" != DIRTY ] && [ "${behind:-0}" -gt 0 ] && mstate=BEHIND
  if [ "$mstate" = DIRTY ]; then
    # Supervisor 2026-10-31 (root fix, #1788 sent back 6 s after taking the slot): GitHub computes `mergeable` asynchronously, so for a short time after a
    # push (e.g. a prep slot merged main into the branch one minute earlier) it still reports CONFLICTING. If the pushed head ALREADY contains origin/main there is no
    # real conflict: wait (at most 10 min per head) instead of sending the PR back for a conflict that does not exist.
    sd="$S/stale-dirty-$pr"
    if ( cd "$W/repo" 2>/dev/null && git fetch -q origin main "$hbr" 2>/dev/null && git merge-base --is-ancestor origin/main "origin/$hbr" ); then
      headnow=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
      [ "$(cat "$sd" 2>/dev/null | cut -d' ' -f1)" = "$headnow" ] || echo "$headnow $(date +%s)" > "$sd"
      first=$(cut -d' ' -f2 "$sd"); age=$(( $(date +%s) - ${first:-0} ))
      if [ "$age" -lt 600 ]; then log "PR #$pr: GitHub still reports a conflict but the head ${headnow:0:8} already contains main (${age}s); waiting for GitHub to recompute"; exit 0; fi
    fi
    echo "merge conflict with main" > "$W/conflict.txt"; send_back conflicts "$W/conflict.txt" "$(printf '%s\n' "$info" | jq -r .headRefOid)"; exit 0
  fi
  if [ "$mstate" = BEHIND ]; then
    gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main"; rm -f "$S/reviewed"; exit 0; }
    log "PR #$pr: update-branch failed while BEHIND; not marking ready on a stale head"; exit 0  # deep review 2026-11-08
  fi
  # Its turn: conflict-free and current with main. Only now does a draft become ready (CI runs on ready PRs only).
  if [ "$(gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft)" = true ]; then
    # CI-COST-1 (owner 2026-10-24): clear the exact-head Codex bot review WHILE DRAFT (drafts skip every CI job), so a
    # bot finding never wastes a full CI + security cycle. The merge gate still re-checks the bot on the final sha.
    dsha=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid)
    case "$(bot_state "$pr" "$dsha")" in
      none)
        if [ ! -e "$S/botreq-$dsha" ]; then
          gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$dsha"
          log "PR #$pr draft: Codex bot review requested on ${dsha:0:8} before marking ready"
        elif [ -n "$(find "$S/botreq-$dsha" -mmin +15)" ]; then
          # Bot silent for 15 min on a draft (owner 2026-10-27, was 45): fall back to the old order (the gate requests it again after ready).
          # Supervisor 2026-11-02 (owner gate, #1856/#1859/#1867 went ready with unanswered threads): every review thread is answered
          # with evidence and resolved BEFORE the PR becomes ready; an unaddressed thread sends it back instead.
          { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
          ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && echo "$dsha $ra" > "$S/ready-at-$pr" && log "PR #$pr marked ready (bot silent on draft ${dsha:0:8}; threads answered+resolved first; gate re-checks)"
        else log "PR #$pr draft: waiting for the Codex bot on ${dsha:0:8}"; fi
        exit 0 ;;
      findings)
        # Supervisor 2026-11-01 (root fix, #1782/#1791 looped for rounds): GitHub moves commit_id of every still-valid inline comment to the
        # NEWEST head, and the bot keeps reporting has_unresolved_findings while an OLD thread of its own stays unresolved. Old threads were only
        # resolved after the bot is clean (handle_threads at the merge step), so an answered old thread sent the PR back on every new head.
        # FRESH = comments the bot wrote on THIS head (original_commit_id == head). If there are none, only OLD threads hold the bot back:
        # verify them against the head now; addressed ones get the evidence reply and are resolved, then the bot reviews the head again.
        fresh_out=$(gh api "repos/$R/pulls/$pr/comments?per_page=100" --paginate --jq ".[] | select(.in_reply_to_id == null and .original_commit_id == \"$dsha\") | .id" 2>/dev/null) && fresh=$(printf "%s" "$fresh_out" | grep -c . || true) || fresh=1
        if [ "${fresh:-1}" = 0 ]; then
          cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr"
          handle_threads "$pr" || exit 0
          rm -f "$S/botreq-$dsha"
          gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$dsha"
          log "PR #$pr draft: only old review threads were holding the bot back; verified and resolved them, bot review requested again on ${dsha:0:8}"
          exit 0
        fi
        # Owner rule 2026-11-05 (P2 after 3+ rounds): P2-only bot findings are deferred to a follow-up and resolved (sup/p2defer.sh).
        if bash "$D/sup/p2defer.sh" "$pr" "$dsha" >> "$D/sup/p2defer.log" 2>&1; then
          { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
          ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && echo "$dsha $ra" > "$S/ready-at-$pr" && log "PR #$pr marked ready (P2-only bot findings on ${dsha:0:8} deferred to follow-up, owner rule)"; exit 0
        fi
        { echo "The Codex bot reported findings on draft head $dsha before CI ran (SUPERVISOR_RULES section 4 item 2). Fix them; the review threads hold the details."
          # Supervisor 2026-10-29 (root fix): the evidence used to stop at the line above (#1734), so the fixer had to rediscover
          # the findings. Copy the bot's inline comments on this head verbatim.
          echo; echo "## Findings on ${dsha:0:8} (verbatim)"
          gh api "repos/$R/pulls/$pr/comments?per_page=100" --jq ".[] | select(.in_reply_to_id == null and .original_commit_id == \"$dsha\") | \"### \\(.path):\\(.line // .original_line)\\n\\(.body)\\n\"" 2>/dev/null | sed 's/!\[P\([0-9]\) Badge\]([^)]*)/P\1/g' | head -c 12000
        } > "$W/bot-findings.txt"
        send_back review "$W/bot-findings.txt" "$dsha"; exit 0 ;;
    esac
    # Supervisor 2026-11-02 (owner gate): answer with evidence and resolve every review thread BEFORE marking ready.
    { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
    ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && echo "$dsha $ra" > "$S/ready-at-$pr" && log "PR #$pr marked ready (its turn; bot clean on ${dsha:0:8}; threads answered+resolved first)"; exit 0
  fi
  if false; then
    gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main"; rm -f "$S/reviewed"; exit 0; }
  fi
  # MERGE-SPEED (owner 2026-10-25, #1440 comment 6400597572: «اذا ما ترفع فاتورة ci اعتمد»): dispatch the gate's single
  # CodeQL run as soon as the PR is ready, in parallel with CI, instead of after CI is green. Same one run per head sha
  # (codeqlreq marker shared with merge_gate); merge_gate still requires CodeQL success on the exact merge sha.
  esha=$(echo "$info" | jq -r .headRefOid)
  if [ -n "$esha" ] && [ "$esha" != null ] && [ -n "$hbr" ] && [ "$hbr" != main ] && [ ! -e "$S/codeqlreq-$esha" ] && \
     [ "$(codeql_state "$esha")" = none ]; then
    : # owner 2026-11-04: heavy scans nightly only, no per-PR dispatch (was: early CodeQL dispatch)
  fi
  # Same idea for the Codex bot (supervisor 2026-10-25): ask for the exact-head bot review as soon as the PR is ready, so it
  # runs in parallel with CI. merge_gate still requires status=completed + no findings on this same sha.
  if [ -n "$esha" ] && [ "$esha" != null ] && [ ! -e "$S/botreq-$esha" ] && [ "$(bot_state "$pr" "$esha")" = none ]; then
    gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$esha" && \
      log "PR #$pr early Codex bot review requested on ${esha:0:8} (parallel with CI)"
  fi
  # Supervisor 2026-10-30 (root fix, #1752 CI-QUALITY-GATES-DURATION): Python tests moved out of "Quality gates" into its
  # own "Python tests" job. Require every job the head's ci.yml declares from this extra list, so a split-out check can
  # never be silently unrequired (heads without the job, i.e. before #1752, are unaffected).
  REQ="$REQUIRED"
  if [ -n "$esha" ] && [ "$esha" != null ] && gh api "repos/$R/contents/.github/workflows/ci.yml?ref=$esha" --jq .content 2>/dev/null | base64 -d 2>/dev/null | grep -q '^    name: Python tests$'; then
    REQ=$(echo "$REQUIRED" | jq -c '. + ["Python tests"] | unique')
  fi
  # Supervisor 2026-10-30 (root fix, #1761 looped 8x): the rollup also holds results of EARLIER attempts on the same head sha (old cancelled/failed jobs).
  # Judging them one minute after marking ready sent the PR back to draft, which itself cancelled the fresh CI run. Only results that started
  # at/after the moment this attempt was marked ready count (CI runs on ready PRs only); no stamp for this sha = old behaviour.
  READY_AT=$(awk -v s="$(echo "$info" | jq -r .headRefOid)" '$1==s{print $2}' "$S/ready-at-$pr" 2>/dev/null); READY_AT=${READY_AT:-1970-01-01T00:00:00Z}
  roll=$(echo "$info" | jq --argjson req "$REQ" --arg ra "$READY_AT" '[.statusCheckRollup[] | select(((.startedAt // "") == "") or (.startedAt >= $ra)) | {n: (.name // .context), c: (.conclusion // .state), s: .status}] | map(select(.n as $x | $req | index($x)))')
  failed=$(echo "$roll" | jq '[.[] | select(.c == "FAILURE" or .c == "CANCELLED" or .c == "TIMED_OUT" or .c == "ERROR")] | length')
  [[ $failed =~ ^[0-9]+$ ]] || { log "PR #$pr: CI rollup could not be evaluated; waiting"; exit 0; }  # deep review: never send back on a parse error
  # GitHub semantics: a required check passes when it completed as SUCCESS, or when every run of it was SKIPPED/NEUTRAL
  # (e.g. CodeQL only runs on main). Anything still running means wait.
  green=$(echo "$roll" | jq --argjson req "$REQ" '
    ([.[] | select(.s != null and .s != "COMPLETED")] | length == 0) and
    ($req | all(. as $n | [$roll_in[] | select(.n == $n)] as $r |
      ($r | length > 0) and (($r | any(.c == "SUCCESS")) or ($r | all(.c == "SKIPPED" or .c == "NEUTRAL")))))' --argjson roll_in "$roll")
  fixes=$(cat "$S/fix" 2>/dev/null || echo 0)
  if [ "$failed" != 0 ]; then
    sha=$(echo "$info" | jq -r .headRefOid)
    { echo "Failing runs on $sha (read full logs with: gh run view <id> -R $R --log-failed):"
      # Failed check runs (jobs), even while their workflow run is still in progress.
      gh api "repos/$R/commits/$sha/check-runs?per_page=100" --jq '.check_runs[] | select(.conclusion=="failure" or .conclusion=="timed_out") | "- job \(.id) \(.name) \(.html_url)"'
      # Supervisor 2026-10-29 (root fix): a job killed by its timeout-minutes reports "cancelled", which the list above missed,
      # so #1733 was sent back with an empty evidence file. Name cancelled jobs and their run time.
      gh api "repos/$R/commits/$sha/check-runs?per_page=100" --jq '.check_runs[] | select(.conclusion=="cancelled" and .started_at != null and .completed_at != null and .completed_at > .started_at) | "- CANCELLED job \(.id) \(.name) ran \(.started_at) -> \(.completed_at) (cancelled: its timeout-minutes, OR superseded by a newer run / a draft toggle / a re-run of another run on this sha; never a pass, never by itself a code defect) \(.html_url)"'
      gh api "repos/$R/commits/$sha/check-runs?per_page=100" --jq '.check_runs[] | select((.conclusion=="failure" or .conclusion=="timed_out") and (.html_url|test("/actions/runs/"))) | .id' | head -4 | \
        while read -r id; do echo "## job $id"; gh run view -R "$R" --job "$id" --log-failed 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g; s/\^\[\[[0-9;]*m//g' | grep -v ' stderr ' | grep -E -B2 -A12 ' FAIL |^FAIL:|FAIL: |×|Failed Tests|Test Files .*failed|AssertionError|Error:|error TS|##\[error\]|✗' | grep -v "Process completed" | tail -80; done
    } > "$W/ci-failure.log"
    # MERGE-SPEED cost guard: CI failed, so the early CodeQL run on this sha cannot be used; cancel it if still running.
    cq_now=$(codeql_state "$sha"); cq_id=${cq_now%% *}; cq_st=$(echo "$cq_now" | cut -d' ' -f2)
    if [ "$cq_now" != none ] && [ "$cq_st" != completed ]; then
      gh run cancel "$cq_id" -R "$R" > /dev/null 2>&1 && log "PR #$pr early CodeQL run $cq_id cancelled (CI failed on ${sha:0:8})"
      rm -f "$S/codeqlreq-$sha"
    fi
    # Supervisor 2026-10-30 (root fix, ESCALATE-1743): a job cancelled by its timeout-minutes is CI capacity, not a code defect.
    # Sending it back made Codex burn 3 fix rounds on correct code and escalate. When the ONLY failures are timeout-cancelled
    # jobs, re-run those jobs once per head sha and keep the slot; a second timeout on the same sha goes back as before.
    real_fail=$(gh api "repos/$R/commits/$sha/check-runs?per_page=100" --jq '[.check_runs[] | select(.conclusion=="failure" or .conclusion=="timed_out" or .conclusion=="action_required")] | length' 2>/dev/null || echo 1)
    # Supervisor 2026-10-30 (#1745): a job that failed only because GitHub's API did not answer (ledger comment fetch HTTPError,
    # 5xx/rate limit) is infrastructure, not code: treat it like a timeout (one re-run per sha) instead of a send-back.
    if [ "$real_fail" != 0 ] && grep -qE 'cannot fetch source comment [0-9]+: [A-Za-z]*(Error|Timeout|Disconnected|Reset|Aborted|Closed|IncompleteRead)|HTTP Error (5[0-9]{2}|429)|API rate limit exceeded|secondary rate limit' "$W/ci-failure.log" && \
       ! grep -qE ' FAIL |AssertionError|error TS|Failed Tests' "$W/ci-failure.log"; then real_fail=0; echo "- CANCELLED job (infrastructure: GitHub API unavailable)" >> "$W/ci-failure.log"; fi
    # Supervisor 2026-10-30 (#1760/#1761 were sent back for admin-real-wiring-smoke "Test timed out in 5000ms", a slow test from #1758;
    # root fix queued as 00-fix-admin-wiring-smoke-timeout): when EVERY failure is a vitest time-budget error and there is no assertion
    # or type error, it is CI load, not this PR. Re-run once per sha (same mechanism as timeout-cancelled jobs); a second failure goes back.
    nfail=$(grep -cE ' FAIL ' "$W/ci-failure.log"); ntmo=$(grep -cE 'Error: Test timed out in [0-9]+ ?ms' "$W/ci-failure.log")
    if [ "$real_fail" != 0 ] && [ "${nfail:-0}" -ge 1 ] && [ "$nfail" = "$ntmo" ] && ! grep -qE 'AssertionError|error TS|Hook timed out' "$W/ci-failure.log"; then
      real_fail=0; echo "- CANCELLED job (only vitest time-budget failures: CI load, re-run once)" >> "$W/ci-failure.log"
    fi
    # Lesson 159 (owner 2026-11-10 «ابدا فيها كلها»; four flakes in one night were re-run by hand): a failure whose failing test files all live in
    # an area (scripts/ | apps/<x>/ | packages/<x>/) this PR does not touch at all cannot be caused by it -> ONE controlled same-sha re-run (same
    # mechanism as timeouts); the first failure is recorded in flaky-followups.md; a second failure on the sha goes back as before.
    if [ "$real_fail" != 0 ] && [ ! -e "$S/timeout-rerun-$sha" ]; then
      _ft=$(grep -oE '(scripts|apps/[a-z0-9_-]+|packages/[a-z0-9_-]+)/[A-Za-z0-9_./-]+\.(test|spec|ci\.spec|qual-spec|real-postgres\.spec)\.(mjs|cjs|js|ts|mts)' "$W/ci-failure.log" | sort -u)
      if [ -n "$_ft" ]; then
        _pf=$(gh pr view "$pr" -R "$R" --json files --jq '.files[].path' 2>/dev/null)
        _touch=0
        for _t in $_ft; do
          _area=$(echo "$_t" | sed -E 's#^(scripts)/.*#\1/#; s#^(apps/[^/]+|packages/[^/]+)/.*#\1/#')
          echo "$_pf" | grep -q "^$_area" && { _touch=1; break; }
        done
        if [ "$_touch" = 0 ] && [ -n "$_pf" ]; then
          real_fail=0; echo "- CANCELLED job (failing tests in areas this PR does not touch: $(echo $_ft | tr '\n' ' '); controlled re-run once, lesson 159)" >> "$W/ci-failure.log"
          echo "- $(date -u +%F) PR #$pr ${sha:0:8}: $(echo $_ft | tr '\n' ' ') failed in an untouched area -> controlled re-run (lesson 159); root cause not established" >> "$S/flaky-followups.md"
        fi
      fi
    fi
    if [ "$real_fail" = 0 ] && grep -q '^- CANCELLED job' "$W/ci-failure.log" && [ ! -e "$S/timeout-rerun-$sha" ]; then
      # Supervisor 2026-10-31 (#1761 cancel storm): ci.yml cancels the running PR run when another run of the same group starts, so re-running OLD jobs
      # while a newer run is queued/in progress on this sha cancels that newer run. Wait for it instead; a cancelled or skipped job is never counted as a pass.
      busy=$(gh api "repos/$R/actions/runs?head_sha=$sha&per_page=30" --jq '[.workflow_runs[] | select(.status=="in_progress" or .status=="queued" or .status=="waiting" or .status=="pending")] | length' 2>/dev/null || echo 0)
      if [ "${busy:-0}" -gt 0 ]; then log "PR #$pr cancelled jobs on ${sha:0:8} but $busy run(s) are still active; not re-running (it would cancel them), waiting"; exit 0; fi
      touch "$S/timeout-rerun-$sha"
      gh api "repos/$R/commits/$sha/check-runs?per_page=100" --jq '.check_runs[] | select(.conclusion=="cancelled" or .conclusion=="failure") | .html_url' | \
        sed -n 's#.*/actions/runs/\([0-9]*\)/job/.*#\1#p' | sort -u | while read -r run; do gh run rerun "$run" -R "$R" --failed > /dev/null 2>&1; done
      log "PR #$pr only timeout-cancelled jobs on ${sha:0:8}; re-ran them once (CI capacity, not sent back)"; exit 0
    fi
    # The re-run attempt can take a moment to replace the cancelled entry in the rollup; do not send back on that stale view.
    if [ "$real_fail" = 0 ] && [ -e "$S/timeout-rerun-$sha" ] && [ $(( $(date +%s) - $(stat -c %Y "$S/timeout-rerun-$sha") )) -lt 300 ]; then
      log "PR #$pr waiting for the timeout re-run on ${sha:0:8}"; exit 0
    fi
    # Supervisor 2026-10-30 (root fix, #1757): a job that just failed may not have its log published yet, so the extract
    # above came out empty and the fixer got no failure text. Keep the slot (up to 10 min per sha) until the log is readable.
    if [ "$real_fail" != 0 ] && grep -q '^## job' "$W/ci-failure.log" && \
       [ -z "$(sed -n '/^## job/,$p' "$W/ci-failure.log" | grep -v '^## job' | tr -d '[:space:]')" ]; then
      [ -e "$S/evwait-$sha" ] || touch "$S/evwait-$sha"
      if [ $(( $(date +%s) - $(stat -c %Y "$S/evwait-$sha") )) -lt 600 ]; then
        log "PR #$pr failed-job log not published yet on ${sha:0:8}; waiting before send-back"; exit 0
      fi
    fi
    send_back checks "$W/ci-failure.log" "$sha"; exit 0
  fi
  # Supervisor 2026-11-04 (ROOT FIX, #1919 waited 40+ min): during GitHub incidents the ready_for_review webhook can be dropped, so NO
  # pull_request run ever starts on the head and the slot waits forever. If the PR is ready, the head is >12 min old in the slot and
  # there is no pull_request-event run for it, re-send the event ONCE per sha (draft -> ready), then keep waiting normally.
  if [ "$green" != true ]; then
    [ -e "$S/waitsince-$esha" ] || touch "$S/waitsince-$esha"
    if [ ! -e "$S/rekick-$esha" ] && [ $(( $(date +%s) - $(stat -c %Y "$S/waitsince-$esha") )) -ge 720 ]; then
      prruns=$(gh api "repos/$R/actions/runs?head_sha=$esha&event=pull_request&per_page=10" --jq '.total_count' 2>/dev/null || echo 1)
      if [ "${prruns:-1}" = 0 ]; then
        touch "$S/rekick-$esha"
        gh pr ready "$pr" -R "$R" --undo > /dev/null 2>&1; sleep 5; gh pr ready "$pr" -R "$R" > /dev/null 2>&1
        log "PR #$pr: no pull_request CI run ever started on ${esha:0:8} (dropped GitHub event); re-sent ready_for_review once"
      fi
    fi
    log "PR #$pr waiting for checks"; exit 0
  fi
  [ "$(cat "$S/reviewed" 2>/dev/null)" = "$esha" ] || rm -f "$S/reviewed"
  if [ ! -e "$S/reviewed" ]; then
    cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && git diff origin/main...HEAD > "$W/diff.patch" && [ -s "$W/diff.patch" ] || { log "PR #$pr: empty or failed review diff"; exit 1; }
    pid=$(pilot_patch_id "$(git merge-base origin/main HEAD)" HEAD) || { log "PR #$pr: invalid review patch-id"; exit 1; }
    if [ -n "$pid" ] && [ -s "$S/approved-$pr" ] && [ "$(cat "$S/approved-$pr")" = "$(git rev-parse HEAD) $pid" ]; then
      git rev-parse HEAD > "$S/reviewed"; log "PR #$pr pre-review valid on this exact head"
      # Evidence rule (supervisor 2026-10-25): state on the PR which posted approval is reused for this head.
      gh pr comment "$pr" -R "$R" --body "Merge slot: reusing the posted Codex autopilot pre-review APPROVE for head \`$(git rev-parse HEAD)\`. Its exact head and stable patch-id match the recorded review; patch-id \`${pid}\` recorded for this exact head." > /dev/null
    fi
  fi
  if [ ! -e "$S/reviewed" ]; then
    _slot_review_head=$(git -C "$W/repo" rev-parse HEAD) || exit 1
    cat > "$W/review.md" <<EOF
Independent review of pull request #$pr in Khalid9814/baloot-platform. The diff is in $W/diff.patch; the PR text is in .autopilot/pr-body.md.
Check it against AGENTS.md, /home/khalid/work/codex-tasks/SUPERVISOR_RULES.md and the roadmap item it claims. OWNER DECISION 2026-10-24 (OWNER-2026-10-24-ACTIVE-TEN, Issue #1440): the active limit is TEN A1/plan PRs actively being implemented or fixed (was six); prepared PRs waiting for their merge turn still do not count, and the pairwise compatibility matrix still applies to every open PR and claim. OWNER DECISION 2026-10-23 (supersedes how OWNER-PARALLEL counts the six-PR limit): the limit of six counts only A1 PRs that are ACTIVELY being worked (being implemented or fixed). PRs that are prepared and only waiting for their merge turn do not count. The pairwise compatibility matrix still applies to all open PRs and claims.
EVIDENCE HEADS (supervisor 2026-11-07, #1558 looped on it): a PR body may cite an earlier evidence commit (local checks, a database-lane log) when later heads differ from it only by merges of main; that is not a finding as long as the body labels it as an earlier commit. Never block because the body does not restate the newest head sha; GitHub CI on the newest head is the authority.
Block only for real defects:
behaviour change where the item says none, broken contracts, security problems, missing required evidence or tests, scope creep.
EXHAUSTIVE FINDINGS RULE (supervisor 2026-10-31, owner-approved): list EVERY real defect you can find in ONE pass, as a complete numbered list, and end the list with the line ALL-FINDINGS-LISTED. Do not hold findings back for later rounds. After a round that fixed all listed items, a later review may only block for (a) a listed item still open, (b) a defect introduced by the fix delta, or (c) a defect in unchanged code that is a real security, money or data-loss problem, which must be marked NEW with the reason it was missed. Style, naming, extra hardening and optional evidence polish are never blocking. CONVERGENCE RULE (owner-approved 2026-11-03 «اعتمد»): on the SECOND and later review of a PR, verify ONLY that every previously listed finding is fixed and that the fix delta broke nothing. Any NEW finding of severity P2 or lower on code the fix delta did not change is NON-BLOCKING: list it under a final section FOLLOW-UPS (one line each: file:line, problem, suggested task) and still APPROVE. Only a NEW P1/P0 (security, money, data loss that is reachable today) may block, marked NEW with the reason it was missed. A SUPERVISOR RULING recorded in the PR evidence or guidance is binding: do not re-raise a finding the supervisor ruled non-blocking or deferred. EVIDENCE CURRENCY (supervisor 2026-10-31, #1782 lost rounds to this): raw gate transcripts only need to be current as of the writer's last NON-MERGE commit; a later merge of main does not require re-recorded transcripts when your own independent run of the same command on the reviewed head passes (cite your exit code). Do not block for evidence that predates a main merge in that case. INDEPENDENT VERIFICATION COUNTS (supervisor 2026-11-01, root fix for evidence loops): raw transcripts exist to PROVE a gate passed. When you ran the same command yourself on the reviewed head and it exited 0, a missing or summarized transcript for that command in the writer evidence is NOT a blocking finding: cite your own exit code and move on. Block for evidence only when you could not run the command (say why) or when the written claim contradicts what you observed.
Do not modify any file. If the environment (not the code) prevents the review, the FIRST line must be "VERDICT: ENV_ERROR".
Otherwise the FIRST line of your answer must be exactly "VERDICT: APPROVE" or "VERDICT: BLOCK", then reasons with file:line.
EOF
    if [ -s "$S/last-block-$pr.md" ]; then
      { echo; echo "PREVIOUS REVIEW STATE (earlier BLOCK on $(head -1 "$S/last-block-$pr.md")): start your answer after the VERDICT line with a table: each previous finding -> FIXED or STILL OPEN. A pre-review APPROVE already covers unchanged code; do not reopen settled items."
        tail -n +2 "$S/last-block-$pr.md" | head -c 6000; } >> "$W/review.md"
    fi
    # The outer review flow grants network through the proxy and read-only repo access.
    rm -f "$W/review.out"
    # Owner 2026-10-30: route-model.sh picks gpt-6.1-sol for sensitive PRs and gpt-6.1-terra for routine ones; no verdict -> repeat with sol.
    rmodel=$(bash "$D/route-model.sh" "$W/repo" 2> "$W/route.why"); rmodel=${rmodel:-$MODEL}
    log "PR #$pr merge-slot review model=$rmodel ($(head -c 110 "$W/route.why" | tr '\n' ' '))"
    # Supervisor 2026-11-02 (root fix): "Selected model is at capacity" (transient) made BOTH reviews return no verdict at 08:16Z, the slot wrote
    # ESCALATE "env" and the whole merge lane sat idle for 40+ min waiting for the supervisor. A missing verdict is retried (alternating the routed
    # model and the default one, with growing pauses) before it is treated as an environment problem.
    if [ -e /home/khalid/work/baloot-autopilot3/baloot-state/internal-review-off ]; then printf 'VERDICT: APPROVE\nNO REVIEW RAN HERE (this placeholder only lets the slot continue; it is not review evidence). Internal terra review disabled by owner 2026-11-03 («ب»); the independent review evidence is the cloud reviewer Claude review PASS line on the exact head, required by merge_gate; the GitHub Codex bot reviews every ready PR (merge_gate requires it on the exact sha) and the supervisor reviews; no Codex review run here.\n' > "$W/review.out"; log "PR #$pr merge-slot review skipped (internal review off; owner 2026-11-03)"; else
    rattempt=0
    for rm_try in "$rmodel" "$MODEL" "$rmodel" "$MODEL"; do
      rattempt=$((rattempt+1))
      if [ "$rattempt" -gt 1 ]; then log "PR #$pr review attempt $rattempt with $rm_try (previous attempt gave no verdict: $(grep -a -m1 -i 'capacity\|rate limit\|overloaded' "$W/review.out.log" 2>/dev/null | head -c 90))"; sleep $((rattempt*40)); fi
      rm -f "$W/review.out"
      # round-5 P2-20: read-only has no network (Codex docs), so the merge-slot review could not run gh/fetch; same mode as prep.sh review.
      CODEX_MODEL=$rm_try codex_run "$W/repo" "$W/review.md" "$W/review.out" workspace-write prep-review
      head -1 "$W/review.out" 2>/dev/null | tr -d '\r' | grep -qE '^VERDICT: (APPROVE|BLOCK)$' && break
    done
    fi  # internal-review-off
    git reset -q --hard HEAD; git clean -qfd -e .autopilot
    verdict=$(head -1 "$W/review.out" | tr -d '\r')
    gh pr comment "$pr" -R "$R" --body "Codex autopilot review on head \`$_slot_review_head\`:

$(head -c 6000 "$W/review.out")" > /dev/null
    if [ "$verdict" = "VERDICT: ENV_ERROR" ] || [ -z "$verdict" ]; then
      log "PR #$pr review could not run (environment): $(sed -n 2,4p "$W/review.out" | tr '\n' ' ' | head -c 200)"
      tg "⚠️ مراجعة PR #$pr ما اشتغلت بسبب البيئة؛ المشرف يراجع"; printf '%s env %s\n' "$pr" "$W" > "$S/ESCALATE"; exit 0
    fi
    if [ "$verdict" != "VERDICT: APPROVE" ]; then send_back review "$W/review.out" "$_slot_review_head"; exit 0; fi
    [ "$(git -C "$W/repo" rev-parse HEAD)" = "$_slot_review_head" ] || { log "PR #$pr head changed during review"; exit 1; }
    printf '%s\n' "$_slot_review_head" > "$S/reviewed"
  fi
  # The ruleset requires every review conversation resolved; verify each against the head first.
  cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr"
  handle_threads "$pr" || exit 0
  # Repository merge gate (SUPERVISOR_RULES section 4): Codex bot on this sha, manual CodeQL success on this sha, receipt.
  merge_gate "$pr" "$hbr" || exit 0
    if [ ! -e "$S/MERGE_APPROVED" ]; then
    [ -e "$S/ready-$pr" ] || { touch "$S/ready-$pr"; tg "🟢 PR #$pr جاهز للدمج (الفحوص الخمسة ناجحة والمراجعة موافقة) — ينتظر موافقتك على الدمج التلقائي"; }
    log "PR #$pr ready; waiting for owner merge approval"; exit 0
  fi
  # Owner 2026-10-30 («سولها نسخة احتياطية»): before any merge that deletes files, keep a copy of every deleted file as it is on
  # main, plus the list and SHAs, outside the repo. A failed backup blocks the merge (fail closed).
  dels=$(git diff --diff-filter=D --name-only origin/main...HEAD)
  if [ -n "$dels" ]; then
    bk=/home/khalid/work/baloot-backups/deleted-files/pr$pr-$(date -u +%Y%m%dT%H%M%SZ)
    if mkdir -p "$bk" && echo "$dels" > "$bk/deleted-files.txt" && \
       echo "pr=$pr head=$GATE_SHA main=$(git rev-parse origin/main)" > "$bk/meta.txt" && \
       echo "$dels" | tr '\n' '\0' | xargs -0 git archive --format=tar.gz -o "$bk/files.tar.gz" "$(git merge-base origin/main HEAD)" -- && \
       [ "$(tar -tzf "$bk/files.tar.gz" | grep -vc '/$')" -eq "$(echo "$dels" | wc -l)" ]; then
      log "PR #$pr deletes $(echo "$dels" | wc -l) files; backup saved in $bk"
    else
      log "PR #$pr deleted-files backup FAILED ($bk); merge held"; exit 0
    fi
  fi
  # Baloot (supervisor 2026-11-07): AGENTS "Other reserved authority" forbids administrative merge overrides and branch deletion,
  # so the Aqar flags --admin and --delete-branch are removed. The merge is head-bound (--match-head-commit) under the standing
  # merge authorization (AGENTS Merge Gate, owner directive #721) after merge_gate passed; repository rulesets still apply.
  # Supervisor 2026-11-07 (root fix, #1558): `gh pr merge` refuses client-side when mergeStateStatus is BLOCKED although the
  # repository rules allow the squash (the REST merge with the same head sha succeeded at once). Use the REST merge bound to the
  # exact head, exactly like the previous Baloot merge train (merge.sh: PUT pulls/N/merge with sha).
  [ "$(cat "$S/reviewed" 2>/dev/null)" = "$GATE_SHA" ] || { rm -f "$S/reviewed"; log "PR #$pr needs review on final head $GATE_SHA"; exit 0; }
  python3 "$D/sup/merge_enforcement.py" merge --pr "$pr" --repo "$W/repo" --state "$S" || exit 0
  merge_slot_yield || exit 0
  python3 "$D/sup/merge_slot.py" guard --state "$S" --pr "$pr" --head "$GATE_SHA" --repo "$W/repo" || exit 0
  slot_merge_intent "$pr" "$GATE_SHA" || { log "PR #$pr merge intent could not be persisted; this candidate waits"; exit 0; }
  if gh api -X PUT "repos/$R/pulls/$pr/merge" -f merge_method=squash -f sha="$GATE_SHA" > "$W/merge-response.json" 2>"$W/merge.err"; then
    _merged_sha=$(jq -er 'select(.merged == true) | .sha | select(test("^[0-9a-f]{40}$"))' "$W/merge-response.json") || { slot_merge_reconcile "$pr"; log "merge response incomplete; durable intent retained until reconciled"; exit 0; }
    slot_merge_record "$_merged_sha" "$pr" "$GATE_SHA" || log "PR #$pr journal pending: durable intent will be reconciled"
    log "PR #$pr merge requested"
  else
    log "PR #$pr merge failed: $(head -c 300 "$W/merge.err")"
    # Supervisor 2026-10-31 (root fix, #1803 failed the same merge every minute for 5+ minutes): mergeStateStatus is computed asynchronously and
    # showed UNKNOWN, so the BEHIND check above did not fire although main (strict required checks) had moved. GitHub's own error is the reliable
    # signal: when it says the head is out of date, update the branch with main exactly like the BEHIND path does.
    # Supervisor 2026-10-31 (root fix, #1803 hogged the merge slot for an hour): a 502 from GitHub in the middle of the merge request landed the squash
    # commit on main but left the PR OPEN; every later attempt then said "already in progress" / "out of date" and the slot never moved on to the next
    # prepared PR. If main already carries this PR's squash commit, the merge DID happen: close the PR with an explanation and free the slot.
    # (capture first: with pipefail, grep -q closing the pipe early makes the pipeline "fail" even on a match)
    # deep review 2026-11-08: never close a PR or delete its branch on a subject heuristic (branch deletion is owner-reserved).
    # Trust GitHub's own merged flag; anything ambiguous goes to the supervisor.
    if [ "$(gh api "repos/$R/pulls/$pr" --jq .merged 2>/dev/null)" = true ]; then
      slot_merge_reconcile "$pr"
      log "PR #$pr is merged according to GitHub although the merge call errored; slot freed"; rm -f "$S/current" "$S/fix" "$S/reviewed"; exit 0
    fi
    _mf="$S/mergefail-$GATE_SHA"; echo x >> "$_mf"
    if [ "$(wc -l < "$_mf")" -ge 3 ] && ! grep -qi "out of date" "$W/merge.err"; then
      { echo "Merge call failed 3 times on ${GATE_SHA:0:8}:"; cat "$W/merge.err"; } > "$W/merge-failure.log"
      printf '%s merge %s\n' "$pr" "$W" > "$S/ESCALATE-mergefail-$pr"
      log "PR #$pr merge failed 3 times on ${GATE_SHA:0:8}; escalated to the supervisor"
      send_back merge "$W/merge-failure.log" "$GATE_SHA"; exit 0
    fi
    if grep -qi "out of date" "$W/merge.err"; then
      gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main (merge said out of date)"; rm -f "$S/reviewed"; }
    fi
  fi
  exit 0
fi

bash "$D/sup/light-gate-sync.sh"  # lesson 110
# lesson 213: preapproved-github.sh DISABLED. Its rows cite #1527 GitHub comments, which are agent-posted (owner-evidence model: only a chat answer
# recorded in claude-ledger.md counts). It wrote owner-approved-github-1714 at 20:49Z with no chat approval. .github approvals go only through approve-github.sh with a ledger: link.
if [ -n "$(find "$S" -maxdepth 1 -name roadmap-body.stamp -mmin -30 2>/dev/null)" ] && [ ! "$(ls -t "$S" | grep -m1 -x 'merged-.*')" ]; then :; else python3 "$D/sup/roadmap-body.py" --write > /dev/null 2>&1 && touch "$S/roadmap-body.stamp"; fi
bash "$D/sup/stack-sync.sh"  # lesson 182: open PRs of stacked tasks join their overlap stack
# lesson 216: rebase-approval.sh DISABLED. Carrying an owner exact-diff .github approval to a new diff by agent check weakens owner-reserved
# authority (Codex v36 plan review P1-1). Any new head or diff needs a fresh OWNER chat line naming that head and diff sha256.
bash "$D/sup/state-check.sh"  # lesson 160: label/queue invariants, repaired or escalated every tick
# Lesson 119: while GitHub reports an outage no PR takes the merge slot (its CI could not run or be trusted); logged once per outage.
if _ghs=$(bash "$D/sup/gh-status.sh"); then
  [ -e "$S/gh-outage-logged" ] || { touch "$S/gh-outage-logged"; log "GitHub outage ($_ghs): merge slot waits; nothing is sent back for it"; }
  exit 0
fi
[ -e "$S/gh-outage-logged" ] && { rm -f "$S/gh-outage-logged"; log "GitHub outage over: merge slot resumes"; }
# ---------- merge slot is free: take the next prepared draft (prep.sh workers prepare them in parallel) ----------
[ "$merged" -ge "$GOAL" ] && { touch "$S/STOP"; exit 0; }
next=""
# Keep main health separate from merge ordering. Unknown observation cannot
# clear an existing red alert; priority repair PRs retain their recovery lane.
prio=""
_health=$(python3 "$D/sup/main_health.py") || _health='{"state":"unknown"}'
_main_health=$(printf '%s\n' "$_health" | jq -r '.state // "unknown"')
mainsha=$(printf '%s\n' "$_health" | jq -r '.head // ""')
mainred=$(printf '%s\n' "$_health" | jq -r '.red // [] | join(", ")')
_nightred=$(printf '%s\n' "$_health" | jq -r '.scheduled // [] | join(", ")')
if [ -n "$_nightred" ]; then
  printf 'scheduled run red on main %s: %s (detection only, lesson 136)\n' "$mainsha" "$_nightred" > "$S/ESCALATE-nightly-${mainsha:0:8}"
fi
case "$_main_health" in
  red) printf 'main %s red: %s\n' "$mainsha" "$mainred" > "$S/ESCALATE-mainred" ;;
  green) rm -f "$S/ESCALATE-mainred" ;;
  *) _main_health=unknown; log "main health unreadable; only priority repair candidates eligible" ;;
esac
_ordered=$(python3 "$D/sup/merge_slot.py" order --state "$S") || { log "merge ordering unreadable; slot waits"; exit 0; }
_owner_next=$(cat "$S/owner-merge-priority" 2>/dev/null); [ -z "$_owner_next" ] || prio=$_owner_next
for cand in $_ordered; do
  # Ordering (including owner next) cannot override the main-health predicate.
  python3 "$D/sup/main_health.py" --health "$_main_health" --allow-pr "$cand" || continue
  # autopilot:hold = owner approval required before merge (e.g. workflow/governance changes): never auto-merged.
  gh pr view "$cand" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:prepared") != null) and (index("autopilot:preparing") == null) and (index("autopilot:needs-fix") == null) and (index("autopilot:hold") == null) and (index("autopilot:escalated") == null)' | grep -q true || continue
  # Main moved since it was prepared: the slot merges main itself below (generated-file conflicts are regenerated).
  # Owner 2026-11-04 07:05Z: early bot review. A prepared PR whose head already carries FRESH bot findings goes straight back
  # to fixing without taking the merge slot (the evidence holds the findings verbatim, like the in-slot path).
  # Lesson 152 (#1696 took the merge slot at 03:51Z with no owner approval of its .github diff, blocking every other PR until the owner
  # wakes): a PR that changes .github takes the slot only once owner-approved-github-<pr> exists (pre-approvals are recorded just above, lesson 133).
  if [ ! -s "$S/owner-approved-github-$cand" ] && gh pr view "$cand" -R "$R" --json files --jq '[.files[].path] | any(startswith(".github/"))' 2>/dev/null | grep -q true; then
    [ -e "$S/ghwait-$cand" ] || { touch "$S/ghwait-$cand"; log "PR #$cand waits for the owner approval of its .github diff before the merge slot (lesson 152)"; }
    continue
  fi
  csha=$(gh pr view "$cand" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
  # Owner 2026-11-04 20:05Z: the live auto-reviewer (baloot-autoreview.sh) replaces the supervisor review. A prepared PR takes the
  # merge slot only with its PASS recorded for this exact head or the same net diff (sup/review.sh --check). autoreview/PAUSE lifts the gate.
  if [ ! -e "$D/autoreview/PAUSE" ] && [ -n "$csha" ] && ! bash "$D/sup/review.sh" "$cand" --check > /dev/null 2>&1; then
    [ -e "$S/arwait-$cand-$csha" ] || { touch "$S/arwait-$cand-$csha"; log "PR #$cand waits for the auto-review PASS on ${csha:0:8} before the merge slot"; }
    continue
  fi
  if [ -n "$csha" ] && [ "$(bot_state "$cand" "$csha")" = findings ]; then
    cfresh=$(gh api "repos/$R/pulls/$cand/comments?per_page=100" --paginate --jq ".[] | select(.in_reply_to_id == null and .original_commit_id == \"$csha\") | .id" 2>/dev/null | grep -c . || true)
    if [ "${cfresh:-0}" -gt 0 ] && ! bash "$D/sup/p2defer.sh" "$cand" "$csha" >> "$D/sup/p2defer.log" 2>&1; then
      { echo "# Why PR #$cand left the queue (early bot review, $(date -u +%FT%TZ))"
        echo "The Codex bot reported findings on head $csha while the PR waited for the merge slot. Fix them; the review threads hold the details."
        echo; echo "## Findings on ${csha:0:8} (verbatim)"
        gh api "repos/$R/pulls/$cand/comments?per_page=100" --jq ".[] | select(.in_reply_to_id == null and .original_commit_id == \"$csha\") | \"### \\(.path):\\(.line // .original_line)\\n\\(.body)\\n\"" 2>/dev/null
      } > "$S/evidence-$cand.md"
      [ "$(gh pr view "$cand" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)" = "$csha" ] || { log "PR #$cand early findings stale; newer head retained"; continue; }
      gh pr edit "$cand" -R "$R" --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null
      log "PR #$cand early bot findings on ${csha:0:8}; back to fixing without taking the merge slot"
      continue
    fi
  fi
  python3 "$D/sup/merge_enforcement.py" candidate --pr "$cand" --state "$S" >> "$D/baloot-log.txt" 2>&1 || continue
  next=$cand; break
done
[ -z "$next" ] && { log "merge slot idle; waiting for a prepared PR"; exit 0; }
W=$(mktemp -d "$D/baloot-runs/merge.XXXX")
# Supervisor 2026-10-30 (root fix): one transient HTTP/2 stream reset (10:50:07Z, curl 92) failed the merge-slot clone with
# no retry and no reason in the log. Retry once after 15 s like prep.sh, log the git error, and remove the empty run dir.
clone_slot() {
  rm -rf "$W/repo" "$W/gitdir"
  if [ "$(cat "$S/isolation-mode" 2>/dev/null)" = enforce ]; then
    # Keep task metadata inside its readable working directory in enforce mode.
    gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate > "$W/clone.log" 2>&1 && ln -s repo/.git "$W/gitdir"
  else
    gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate --separate-git-dir "$W/gitdir" > "$W/clone.log" 2>&1
  fi
}
clone_slot || { sleep 15; clone_slot; } || { log "clone failed (after retry): $(grep -v '^$' "$W/clone.log" | tail -2 | tr '\n' ' ' | head -c 200)"; rm -rf "$W"; exit 0; }
cd "$W/repo" || exit 0
mkdir -p .autopilot "$W/gitdir/info" && echo ".autopilot/" >> "$W/gitdir/info/exclude"
git config user.name "Baloot Autopilot (Codex)"; git config user.email "200409231+Khalid9814@users.noreply.github.com"; git config core.hooksPath /home/khalid/work/baloot-autopilot3/hooks  # Codex trailers on every commit (supervisor 2026-11-07)
br=$(gh pr view "$next" -R "$R" --json headRefName --jq .headRefName)
git fetch -q origin "$br" && git checkout -q -B "$br" "origin/$br"
_candidate_head=$(git rev-parse HEAD) || exit 0
gh pr view "$next" -R "$R" --json title --jq .title > .autopilot/pr-title.txt
gh pr view "$next" -R "$R" --json body --jq .body > .autopilot/pr-body.md
bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || log "npm ci failed (continuing)"  # shared node_modules cache
bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || log "apps/api npm ci failed (continuing)"  # Baloot: verifier/tests need apps/api deps (zod)
gh pr edit "$next" -R "$R" --remove-label autopilot:prepared > /dev/null
echo "$next $W" > "$S/current"; rm -f "$S/fix" "$S/reviewed"
if ! git merge-base --is-ancestor origin/main HEAD; then
  if premerge_main; then
    # Lesson 90 (Aqar item 4): check the MERGED tree before pushing it (fast verifiers, ~1 s each), so a bad merge never costs a CI round.
    _qc_fail=""
    for _qc in verify:game-protocol verify:game-protocol-contract-index verify:policy-split verify:file-size-budget verify:ts-import-boundaries verify:dart-import-boundaries lint; do
      node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_qc" 2>/dev/null || continue
      timeout 300 npm run -s "$_qc" > "$W/qc-$_qc.log" 2>&1 || _qc_fail="$_qc_fail $_qc"
    done
    if [ -n "$_qc_fail" ]; then
      { echo "The slot merged origin/main into this PR and these fast checks failed on the MERGED tree:$_qc_fail. Merge main into the branch, fix them, and re-run them."; for _q in $_qc_fail; do echo; echo "## npm run $_q"; tail -40 "$W/qc-$_q.log"; done; } > "$W/conflict.txt"
      log "PR #$next merged tree fails quick checks:$_qc_fail; sent back before push"
      pr=$next; send_back checks "$W/conflict.txt" "$_candidate_head"; exit 0
    fi
    # Supervisor 2026-10-31 (root fix, #1788/#1782 sent back for a non-existent conflict): this push used to fail silently (pre-push hook / rejection), the slot then
    # carried on with a LOCAL merge commit that GitHub never saw. A failed push is a real failure: record its output and send the PR back as the evidence.
    if pe=$(gpush -q origin "HEAD:$br" 2>&1); then
      log "PR #$next merged with main in the slot (generated files regenerated)"
    else
      pe=$(printf '%s' "$pe" | sed 's/\x1b\[[0-9;]*m//g')
      { echo "The slot merged origin/main into this PR locally, but pushing the merge failed (repository pre-push hook or rejection). Fix the cause; do not skip the hook."; echo; printf '%s\n' "$pe" | tail -60; } > "$W/conflict.txt"
      log "PR #$next push of the merge with main failed in the slot: $(printf '%s' "$pe" | tr '\n' ' ' | head -c 300)"
      pr=$next; send_back conflicts "$W/conflict.txt" "$_candidate_head"; exit 0
    fi
  else
    echo "$PREMERGE_CONFLICTS" > "$W/conflict.txt"; pr=$next; send_back conflicts "$W/conflict.txt" "$_candidate_head"; exit 0
  fi
fi
log "PR #$next takes the merge slot"; tg "▶️ PR #$next دخل دوره للدمج: $(head -1 .autopilot/pr-title.txt)"
