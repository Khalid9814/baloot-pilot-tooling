#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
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
if [ -z "$(find "$S/.last-clean" -mmin -30 2>/dev/null)" ]; then touch "$S/.last-clean"; systemd-run --user --collect --unit="baloot-clean-runs-$(date +%s)" /usr/bin/python3 -B "$D/sup/run-landed.py" clean-runs.sh > /dev/null 2>&1 || true; fi
LOG=$D/baloot-log.txt
GOAL=1000
MAX_FIX=4
# Owner 2026-10-23: reviews (merge-slot review, review-thread checks) use Sol; writing runs use Luna.
MODEL=gpt-6.1-terra  # OWNER 2026-11-03: sol stopped, terra for all reviews
WRITER_MODEL=gpt-6-luna
# Supervisor 2026-11-07 (root fix: the Aqar list never appears on Baloot, so #1676 waited forever on all-green CI).
# AGENTS: discover the required checks from the live ruleset of main every run; fail closed (wait) if it cannot be read.
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[]] | unique_by([.context,.integration_id])' 2>/dev/null)
# deep review 2026-11-08: an error body (JSON or HTML) is not a ruleset; validate the shape, keep the fail-closed sentinel
printf '%s\n' "$REQUIRED" | python3 -c 'import json,sys; sys.path.insert(0,sys.argv[1]); from required_checks import valid; sys.exit(0 if valid(json.load(sys.stdin)) else 1)' "$D/sup" > /dev/null 2>&1 || REQUIRED='["__ruleset_unreadable__"]'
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
  ( local response; . "$f"; [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ] && \
    response=$(curl --fail-with-body -sS --write-out '\n%{http_code}' "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" --data-urlencode "text=Baloot: $1") && printf '%s' "$response" | jq -es 'length==2 and (.[0]|type=="object" and .ok==true) and (.[1]|type=="number" and .>=200 and .<300)' >/dev/null )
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
  local pr=$1 out rc i d; shift; [[ $pr =~ ^[1-9][0-9]*$ ]] || return 2
  for i in 1 2 3 4 5 6; do
    local expected; expected=$(git rev-parse "origin/$br") || return 1
    out=$(python3 "$D/sup/publication_fence.py" "$S" "$pr" "$expected" -- git push "$@" 2>&1); rc=$?
    [ "$rc" = 0 ] && { [ -n "$out" ] && printf '%s\n' "$out"; return 0; }
    printf '%s' "$out" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' || break
    [ "$i" = 6 ] && break
    d=$(( 15 * (1 << (i - 1)) )); [ "$d" -gt 240 ] && d=240
    echo "$(date -u +%FT%TZ) [push] network error (attempt $i), retrying in ${d}s: $(printf '%s' "$out" | tr '\n' ' ' | head -c 160)" >> "${LOG:-/dev/null}"
    sleep "$d"
  done
  printf '%s\n' "$out"; return "$rc"
}

slot_blocker() { # stage, reason, dependency, judged head, PR, optional detail
  python3 -B "$D/sup/merge_slot.py" blocker --state "$S" --stage "$1" --reason "$2" \
    --dependency "$3" --head "${4:-}" ${5:+--pr "$5"} --detail "${6:-}" || return 1
}
slot_clear_blocker() {
  python3 -B "$D/sup/merge_slot.py" blocker --state "$S" --stage "$1" --status healthy
}

send_back() { # kind, evidence, mandatory judged head; retryable disposition
  local ev="$S/evidence-$pr.md" _ghs hs pending="$S/slot-disposition-$pr" stage draft
  [[ "${3:-}" =~ ^[0-9a-f]{40}$ ]] || { log "PR #$pr send-back refused: missing judged head"; return 2; }
  hs=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null) || { log "PR #$pr send-back deferred: head unreadable"; return 1; }
  if [ "$hs" != "$3" ]; then
    [ ! -d "$pending" ] || mv "$pending" "$pending.stale-$(date +%s)"
    log "PR #$pr head changed since judgment; send-back discarded"; return 0
  fi
  if [ ! -d "$pending" ]; then
    stage=$(mktemp -d "$S/.disposition.XXXXXX") || return 1
    printf '%s\n' "$3" > "$stage/head" && printf '%s\n' "$1" > "$stage/kind" &&
      cp "$2" "$stage/evidence" && mv -T "$stage" "$pending" || { rm -rf "$stage"; return 1; }
  fi
  [ "$(cat "$pending/head")" = "$hs" ] || { log "PR #$pr conflicting disposition intent retained"; return 1; }
  printf '%s disposition pending: %s\n' "$pr" "$pending" > "$S/ESCALATE-disposition-$pr"
  # Preserve the admitted evidence on retries, even if the caller's run is gone.
  stage=$(mktemp "$S/.evidence.XXXXXX") || return 1
  if [ "$1" = checks ] && _ghs=$(bash "$D/sup/gh-status.sh"); then
    { echo "# Why PR #$pr left the merge slot (checks-infra: GitHub outage, $(date -u +%FT%TZ))"; echo "githubstatus.com: $_ghs"; echo "NOT a code failure: make NO code change; the checks re-run after the outage."; cat "$pending/evidence"; } > "$stage"
  else
    { echo "# Why PR #$pr left the merge slot ($1, $(date -u +%FT%TZ))"; cat "$pending/evidence"; } > "$stage"
  fi
  python3 "$D/sup/publication_fence.py" "$S" "$pr" "$3" -- mv -fT "$stage" "$ev" || return 1
  python3 "$D/sup/primary_evidence.py" seal "$ev" "$pr" "$3" "${stage##*/}" || return 1
  draft=$(gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft) || return 1
  if [ "$draft" != true ]; then
    [ "$draft" = false ] && gh pr ready "$pr" -R "$R" --undo >/dev/null 2>&1 || { log "PR #$pr draft transition failed; disposition retained"; return 1; }
  fi
  python3 "$D/sup/publication_fence.py" "$S" "$pr" "$3" -- gh pr edit "$pr" -R "$R" --add-label autopilot:needs-fix >/dev/null || { log "PR #$pr label transition failed; disposition retained"; return 1; }
  # Verify both required remote mutations and the head before retiring custody.
  [ "$(gh pr view "$pr" -R "$R" --json isDraft,headRefOid,labels --jq ".isDraft and .headRefOid == \"$hs\" and ([.labels[].name] | index(\"autopilot:needs-fix\") != null)")" = true ] || return 1
  gh api "repos/$R/actions/runs?head_sha=$hs&event=pull_request&per_page=100" --jq '.workflow_runs[] | select(.status=="in_progress" or .status=="queued" or .status=="waiting" or .status=="pending") | .id' 2>/dev/null |
    while read -r rid; do gh run cancel "$rid" -R "$R" >/dev/null 2>&1; done
  if [ "$(awk '{print $1}' "$S/current" 2>/dev/null)" = "$pr" ]; then rm -f "$S/current" "$S/fix" "$S/reviewed"; fi
  rm -rf "$pending"; rm -f "$S/ESCALATE-disposition-$pr"
  log "PR #$pr sent back for fixing ($1); merge slot freed"
}
slot_disposition_retry() { # Recovery is independent of later review/CI gates.
  local pending pr kind head
  for pending in "$S"/slot-disposition-*; do
    [ -d "$pending" ] || continue
    pr=${pending##*/slot-disposition-}; [[ "$pr" =~ ^[1-9][0-9]*$ ]] || continue
    kind=$(cat "$pending/kind") && head=$(cat "$pending/head") || continue
    send_back "$kind" "$pending/evidence" "$head" || log "PR #$pr disposition retry deferred"
  done
  return 0
}

slot_checks() { # head, required JSON: one authoritative inventory for all early decisions
  R=$R bash "$D/sup/checks-judge.sh" "$1" > "$W/checks-current.tsv" || return 2
  python3 - "$D/sup" "$W/checks-current.tsv" "$2" "$S" "$1" "${pr:-}" <<'CHECKS'
import csv,json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from merge_slot import inventory_summary
try:
    text=Path(sys.argv[2]).read_text()
    required=json.loads(sys.argv[3])
    bad,noncancelled,green=inventory_summary(text,required,state=sys.argv[4],head=sys.argv[5],pr=int(sys.argv[6]) if sys.argv[6] else None)
    print(bad,noncancelled,str(green).lower())
except (OSError,ValueError,TypeError,csv.Error) as error:
    print('early CI evidence unreadable: '+str(error),file=sys.stderr);sys.exit(2)
CHECKS
}
slot_findings_inventory() { # pr, judged head, output; count and evidence consume these same pages
  local pages
  pages=$(gh api "repos/$R/pulls/$1/comments?per_page=100" --paginate --slurp) || return 2
  printf '%s\n' "$pages" | jq -e --arg head "$2" 'if type=="array" and all(.[]; type=="array") then [.[][] | select(.in_reply_to_id == null and .original_commit_id==$head)] else error("incomplete finding pages") end' > "$3"
}
slot_findings_evidence() { # pr, judged head, complete inventory
  printf 'Findings on exact head %s (bounded body excerpt):\n' "$2"
  jq -r '.[] | "### \(.path):\(.line // .original_line) (comment \(.id))\n\(.body)\n"' "$3" > "$3.excerpt" || return 2
  head -c 12000 "$3.excerpt"
  printf '\nComplete finding index; retrieve any omitted text with the named command:\n'
  jq -r --arg repo "$R" '.[] | "- \(.path):\(.line // .original_line) comment \(.id): gh api repos/\($repo)/pulls/comments/\(.id)"' "$3"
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

read -r gov_level gov_slots gov_workers < <(python3 "$D/sup/governor_snapshot.py" "$S/load-level")
export VITEST_MAX_WORKERS=${gov_workers:-2}
exec 9> "$D/.baloot.lock"
flock -n 9 || exit 0
[ -e "$S/STOP" ] && { log "stopped (STOP file)"; exit 0; }
paused=$(gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length 2>/dev/null) || paused=unknown  # deep review: owner stop fails closed
[ "$paused" != 0 ] && { log "paused"; exit 0; }
merged=$(cat "$S/merged" 2>/dev/null || echo 0)
# Lesson 331: detection must alert and continue. Candidate merge gates remain
# enforced even when observation fails; never turn its status into a global stop.
slot_disposition_retry
slot_merge_reconcile
if ! python3 "$D/sup/merge_enforcement.py" observe --state "$S" >> "$D/baloot-log.txt" 2>&1; then
  log "merge_enforcement observe failed (detection only; merge gates still enforced) - CRIT observe-failed"
  printf '%s observe failed; see baloot-log.txt\n' "$(date -u +%FT%TZ)" > "$S/enforcement-observe-failed"
else rm -f "$S/enforcement-observe-failed"; fi

# Agreement production is detection/preparation only (lesson 331).
source "$D/sup/agreement-tick.sh" || log "agreement dispatch failed (advisory; tick continues)"

if [ -s "$S/current" ]; then
  read -r pr W < "$S/current"
  . "$D/sup/resource-lifetime.sh"
  [ ! -d "$W" ] || resource_lease "$W" || exit 0
  [ ! -d "$S/slot-disposition-$pr" ] || { log "PR #$pr waits for its pending disposition"; exit 0; }
  source "$D/sup/merge-slot-yield.sh"; merge_slot_yield || exit 0
  # Supervisor 2026-10-25: a hold label set while the PR is in the slot must free the slot (never merge a held PR).
  _held=$(gh pr view "$pr" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:hold") != null) or (index("autopilot:needs-fix") != null) or (index("autopilot:escalated") != null)' 2>/dev/null) || exit 0  # deep review: unreadable = wait
  if [ "$_held" != false ]; then
    rm -f "$S/current" "$S/fix" "$S/reviewed"; log "PR #$pr has autopilot:hold or needs-fix (supervisor); merge slot freed"; exit 0
  fi
  # Supervisor 2026-11-02 (root fix): an environment escalation older than 15 min is retried automatically instead of freezing the merge lane.
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE" && [ -n "$(find "$S/ESCALATE" -mmin +15 2>/dev/null)" ]; then log "PR #$pr environment escalation older than 15 min: clearing it and retrying"; rm -f "$S/ESCALATE"; fi
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE"; then log "PR #$pr waiting for supervisor (environment)"; exit 0; fi
  info=$(gh pr view "$pr" -R "$R" --json state,headRefOid,mergeable) || { log "gh view failed"; exit 0; }
  state=$(echo "$info" | jq -r .state)
  if [ "$state" = MERGED ]; then
    merged=$((merged + 1)); echo "$merged" > "$S/merged"; rm -f "$S/current" "$S/fix" "$S/reviewed"
    log "PR #$pr merged ($merged/$GOAL)"; tg "✅ اندمج PR #$pr ($merged/$GOAL)"
    # Owner 2026-10-23: keep the Issue #1476 tracker current after every merge (async; log: tracker.log).
    systemd-run --user --collect --unit="baloot-tracker-$pr-$(date +%s)" /usr/bin/python3 -B "$D/sup/run-landed.py" tracker-merge.sh "$pr" > /dev/null 2>&1 || true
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
  # Deployment recovery is part of this admitted merge turn, after the early
  # owner exact-diff question and fresh independent review. Existing Ready heads
  # receive one bounded transition; prior wrapper successes never qualify CI.
  _ready_recovery_rc=0
  python3 "$D/sup/ci_contract.py" recover-ready --state "$S" --pr "$pr" \
    --head "$(printf '%s\n' "$info" | jq -r .headRefOid)" --repo "$W/repo" > "$W/ready-recovery.log" 2>&1 || _ready_recovery_rc=$?
  if [ "$_ready_recovery_rc" = 11 ]; then
    log "PR #$pr Ready proof recovery: $(cat "$W/ready-recovery.log"); waiting for post-Ready CI"
    exit 0
  elif [ "$_ready_recovery_rc" != 0 ]; then
    log "PR #$pr Ready proof recovery waits: $(head -c 300 "$W/ready-recovery.log")"
    exit 0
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
          ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && python3 "$D/sup/ci_contract.py" ready --state "$S" --pr "$pr" --head "$dsha" --stamp "$ra" && log "PR #$pr marked ready (bot silent on draft ${dsha:0:8}; threads answered+resolved first; gate re-checks)"
        else log "PR #$pr draft: waiting for the Codex bot on ${dsha:0:8}"; fi
        exit 0 ;;
      findings)
        # Fresh findings use original_commit_id; old threads are verified first.
        slot_findings_inventory "$pr" "$dsha" "$W/bot-findings.json" || { log "PR #$pr: findings unreadable; waiting"; exit 0; }
        fresh=$(jq length "$W/bot-findings.json")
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
          ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && python3 "$D/sup/ci_contract.py" ready --state "$S" --pr "$pr" --head "$dsha" --stamp "$ra" && log "PR #$pr marked ready (P2-only bot findings on ${dsha:0:8} deferred to follow-up, owner rule)"; exit 0
        fi
        { echo "The Codex bot reported findings on draft head $dsha before CI ran (SUPERVISOR_RULES section 4 item 2). Fix them; the review threads hold the details."
          # Include the findings verbatim (lesson 125).
          echo; echo "## Findings on ${dsha:0:8} (verbatim)"
          slot_findings_evidence "$pr" "$dsha" "$W/bot-findings.json"
        } > "$W/bot-findings.txt"
        send_back review "$W/bot-findings.txt" "$dsha"; exit 0 ;;
    esac
    # Supervisor 2026-11-02 (owner gate): answer with evidence and resolve every review thread BEFORE marking ready.
    { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
    ra=$(date -u +%FT%TZ); gh pr ready "$pr" -R "$R" > /dev/null && python3 "$D/sup/ci_contract.py" ready --state "$S" --pr "$pr" --head "$dsha" --stamp "$ra" && log "PR #$pr marked ready (its turn; bot clean on ${dsha:0:8}; threads answered+resolved first)"; exit 0
  fi
  if false; then
    gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main"; rm -f "$S/reviewed"; exit 0; }
  fi
  # Exact-head CodeQL dispatch is owner-disabled; the merge gate still judges it.
  esha=$(echo "$info" | jq -r .headRefOid)
  if [ -n "$esha" ] && [ "$esha" != null ] && [ -n "$hbr" ] && [ "$hbr" != main ] && [ ! -e "$S/codeqlreq-$esha" ] && \
     [ "$(codeql_state "$esha")" = none ]; then
    : # owner 2026-11-04: heavy scans nightly only, no per-PR dispatch (was: early CodeQL dispatch)
  fi
  # Request exact-head bot review in parallel with CI.
  if [ -n "$esha" ] && [ "$esha" != null ] && [ ! -e "$S/botreq-$esha" ] && [ "$(bot_state "$pr" "$esha")" = none ]; then
    gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$esha" && \
      log "PR #$pr early Codex bot review requested on ${esha:0:8} (parallel with CI)"
  fi
  # Require Python tests when this head declares the split-out job.
  REQ="$REQUIRED"
  if [ -n "$esha" ] && [ "$esha" != null ] && gh api "repos/$R/contents/.github/workflows/ci.yml?ref=$esha" --jq .content 2>/dev/null | base64 -d 2>/dev/null | grep -q '^    name: Python tests$'; then
    REQ=$(echo "$REQUIRED" | jq -c '. + ["Python tests"] | unique')
  fi
  _ci=$(slot_checks "$esha" "$REQ") || { log "PR #$pr: authoritative CI inventory unreadable; waiting"; exit 0; }
  read -r failed real_fail green <<< "$_ci"
  fixes=$(cat "$S/fix" 2>/dev/null || echo 0)
  if [ "$failed" != 0 ]; then
    sha=$(echo "$info" | jq -r .headRefOid)
    _bad=$(awk -F'\t' 'NF && $2=="completed" && $3!="success" && $3!="skipped" && $3!="neutral"' "$W/checks-current.tsv")
    merge_check_evidence "$sha" "$_bad" > "$W/ci-failure.log"
    awk -F'\t' '$2=="completed" && $3=="cancelled" {print "- CANCELLED job " $1 " " $4}' "$W/checks-current.tsv" >> "$W/ci-failure.log"
    # MERGE-SPEED cost guard: CI failed, so the early CodeQL run on this sha cannot be used; cancel it if still running.
    cq_now=$(codeql_state "$sha"); cq_id=${cq_now%% *}; cq_st=$(echo "$cq_now" | cut -d' ' -f2)
    if [ "$cq_now" != none ] && [ "$cq_st" != completed ]; then
      gh run cancel "$cq_id" -R "$R" > /dev/null 2>&1 && log "PR #$pr early CodeQL run $cq_id cancelled (CI failed on ${sha:0:8})"
      rm -f "$S/codeqlreq-$sha"
    fi
    # One controlled same-head rerun for cancellation/infra.
    if [ "$real_fail" != 0 ] && grep -qE 'cannot fetch source comment [0-9]+: [A-Za-z]*(Error|Timeout|Disconnected|Reset|Aborted|Closed|IncompleteRead)|HTTP Error (5[0-9]{2}|429)|API rate limit exceeded|secondary rate limit' "$W/ci-failure.log" && \
       ! grep -qE ' FAIL |AssertionError|error TS|Failed Tests' "$W/ci-failure.log"; then real_fail=0; echo "- CANCELLED job (infrastructure: GitHub API unavailable)" >> "$W/ci-failure.log"; fi
    # Assertion/type failures remain repairs; time-budget-only failures get one rerun.
    nfail=$(grep -cE ' FAIL ' "$W/ci-failure.log"); ntmo=$(grep -cE 'Error: Test timed out in [0-9]+ ?ms' "$W/ci-failure.log")
    if [ "$real_fail" != 0 ] && [ "${nfail:-0}" -ge 1 ] && [ "$nfail" = "$ntmo" ] && ! grep -qE 'AssertionError|error TS|Hook timed out' "$W/ci-failure.log"; then
      real_fail=0; echo "- CANCELLED job (only vitest time-budget failures: CI load, re-run once)" >> "$W/ci-failure.log"
    fi
    # Lesson 159: one controlled rerun for untouched-area failures, recorded for follow-up.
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
      _reruns=$(awk -F'\t' '$2=="completed" && ($3=="cancelled" || $3=="failure") {print $4}' "$W/checks-current.tsv" |
        sed -n 's#.*/actions/runs/\([0-9]*\)/job/.*#\1#p' | sort -u)
      if [ -n "$_reruns" ] && python3 "$D/sup/merge_slot.py" rerun --state "$S" --pr "$pr" --head "$sha" --diagnosis-file "$W/ci-failure.log" --runs $_reruns >"$W/rerun.log" 2>&1; then
        rm -f "$S/ESCALATE-rerun-$pr"
        log "PR #$pr controlled rerun confirmed on ${sha:0:8}"
      else
        printf '%s controlled-rerun unconfirmed; see %s/rerun.log\n' "$pr" "$W" > "$S/ESCALATE-rerun-$pr"
        log "PR #$pr controlled rerun waits for reconciliation; no code round"
      fi
      exit 0
    fi
    # The re-run attempt can take a moment to replace the cancelled entry in the rollup; do not send back on that stale view.
    if [ "$real_fail" = 0 ] && [ -e "$S/timeout-rerun-$sha" ] && [ $(( $(date +%s) - $(stat -c %Y "$S/timeout-rerun-$sha") )) -lt 300 ]; then
      log "PR #$pr waiting for the timeout re-run on ${sha:0:8}"; exit 0
    fi
    # Wait briefly for newly failed jobs to publish their logs.
    if [ "$real_fail" != 0 ] && python3 "$D/sup/check_log_status.py" "$S" "$pr" "$sha" "$W/ci-log-status.json"; then
      log "PR #$pr failed-job logs not yet available on ${sha:0:8}; bounded same-head wait"; exit 0
    fi
    send_back checks "$W/ci-failure.log" "$sha"; exit 0
  fi
  # Re-send a missing Ready webhook once after twelve minutes on this head.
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
Author (Codex) complete final-head self-assessment of pull request #$pr in Khalid9814/baloot-platform, head $_slot_review_head. The diff is in $W/diff.patch; the PR text is in .autopilot/pr-body.md. Assess the full task scope, correctness, negative paths, tests, safety, and current-base compatibility yourself, including any integration with main. Record your own actual verdict and evidence. This is the author's assessment; Claude supplies the independent review separately. Do not claim another agent's agreement.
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
    [ "$(git -C "$W/repo" rev-parse HEAD)" = "$_slot_review_head" ] && \
      [ "$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid)" = "$_slot_review_head" ] || { log "PR #$pr head changed during author assessment"; exit 1; }
    gh pr comment "$pr" -R "$R" --body "Codex autopilot author-assessment on head \`$_slot_review_head\`:

$(head -c 6000 "$W/review.out")" > /dev/null || exit 1
    if [ "$verdict" = "VERDICT: ENV_ERROR" ] || [ -z "$verdict" ]; then
      log "PR #$pr review could not run (environment): $(sed -n 2,4p "$W/review.out" | tr '\n' ' ' | head -c 200)"
      tg "⚠️ مراجعة PR #$pr ما اشتغلت بسبب البيئة؛ المشرف يراجع"; printf '%s env %s\n' "$pr" "$W" > "$S/ESCALATE"; exit 0
    fi
    if [ "$verdict" != "VERDICT: APPROVE" ]; then send_back review "$W/review.out" "$_slot_review_head"; exit 0; fi
    python3 "$D/sup/merge_author.py" --author-only --state "$S" --pr "$pr" --head "$_slot_review_head" || exit 1
    [ "$(git -C "$W/repo" rev-parse HEAD)" = "$_slot_review_head" ] || { log "PR #$pr head changed during review"; exit 1; }
    printf '%s\n' "$_slot_review_head" > "$S/reviewed"
  fi
  # The ruleset requires every review conversation resolved; verify each against the head first.
  cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr"
  handle_threads "$pr" || exit 0
  # Repository merge gate (SUPERVISOR_RULES section 4): Codex bot on this sha, manual CodeQL success on this sha, receipt.
  merge_gate "$pr" "$hbr" > "$W/merge-gate.last" 2>&1; _gate_rc=$?
  cat "$W/merge-gate.last"
  if [ "$_gate_rc" != 0 ]; then
    if [ "$(awk '{print $1}' "$S/current" 2>/dev/null)" = "$pr" ]; then
      slot_blocker "gate-$pr" merge-gate-refused "merge-gate rc=$_gate_rc log=$W/merge-gate.last" "${GATE_SHA:-}" "$pr" "$(tail -c 600 "$W/merge-gate.last")"
    else
      slot_clear_blocker "gate-$pr" || exit 1
    fi
    exit "$_gate_rc"
  fi
  slot_clear_blocker "gate-$pr" || exit 1
    if [ ! -e "$S/MERGE_APPROVED" ]; then
    [ -e "$S/ready-$pr" ] || { touch "$S/ready-$pr"; tg "🟢 PR #$pr جاهز للدمج (الفحوص الخمسة ناجحة والمراجعة موافقة) — ينتظر موافقتك على الدمج التلقائي"; }
    log "PR #$pr ready; waiting for owner merge approval"; exit 0
  fi
  # Owner requirement: archive every main-side deleted file before merging.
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
  # Final guard refreshes the candidate/owner holders before the SHA-bound PUT.
  [ "$(cat "$S/reviewed" 2>/dev/null)" = "$GATE_SHA" ] || { rm -f "$S/reviewed"; log "PR #$pr needs review on final head $GATE_SHA"; exit 0; }
  _judged_base=$(git -C "$W/repo" rev-parse origin/main) || { log "PR #$pr judged base unreadable"; exit 0; }
  _guard_rc=0
  python3 "$D/sup/merge_slot.py" guard --state "$S" --pr "$pr" --head "$GATE_SHA" --base "$_judged_base" --repo "$W/repo" || _guard_rc=$?
  case "$_guard_rc" in 12|13) merge_slot_yield; exit 0 ;; 0) : ;; *) exit 0 ;; esac
  if (
    flock -x 7 || exit 1
    # Check and PUT share the lifecycle mutex. A stop cannot enter between them.
    python3 - "$D/sup" "$S" "$pr" <<'LIFECYCLE' || exit 1
import sys
sys.path.insert(0,sys.argv[1])
from pr_lifecycle import apply_locked
apply_locked(sys.argv[2],int(sys.argv[3]),'check')
LIFECYCLE
    slot_merge_intent "$pr" "$GATE_SHA" || exit 1
    gh api -X PUT "repos/$R/pulls/$pr/merge" -f merge_method=squash -f sha="$GATE_SHA"
  ) 7>"$S/.claimlock.mutex" > "$W/merge-response.json" 2>"$W/merge.err"; then
    _merged_sha=$(jq -er 'select(.merged == true) | .sha | select(test("^[0-9a-f]{40}$"))' "$W/merge-response.json") || { slot_merge_reconcile "$pr"; log "merge response incomplete; durable intent retained until reconciled"; exit 0; }
    slot_merge_record "$_merged_sha" "$pr" "$GATE_SHA" || log "PR #$pr journal pending: durable intent will be reconciled"
    log "PR #$pr merge requested"
  else
    log "PR #$pr merge failed: $(head -c 300 "$W/merge.err")"
    # An out-of-date head needs base integration. On an ambiguous PUT response,
    # trust GitHub's merged flag; never close/delete by a commit-subject heuristic.
    if [ "$(gh api "repos/$R/pulls/$pr" --jq .merged 2>/dev/null)" = true ]; then
      slot_merge_reconcile "$pr"
      log "PR #$pr is merged according to GitHub although the merge call errored; retain current for normal completion accounting next tick"; exit 0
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
_nightred=$(python3 -B "$D/sup/merge_slot.py" scheduled --state "$S" --health-json "$_health") || { log "scheduled health classification unreadable"; _nightred=$(printf '%s\n' "$_health" | jq -r '.scheduled // [] | join(", ")'); }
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
  csha=$(gh pr view "$cand" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
  [[ "$csha" =~ ^[0-9a-f]{40}$ ]] || { slot_blocker "admission-$cand" head-observation-failed GitHub-head "" "$cand"; continue; }
  # Ordering (including owner next) cannot override the main-health predicate.
  python3 "$D/sup/main_health.py" --health "$_main_health" --allow-pr "$cand" || { slot_blocker "admission-$cand" main-health-refused main-health "$csha" "$cand" "$_health"; continue; }
  # autopilot:hold = owner approval required before merge (e.g. workflow/governance changes): never auto-merged.
  gh pr view "$cand" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:prepared") != null) and (index("autopilot:preparing") == null) and (index("autopilot:needs-fix") == null) and (index("autopilot:hold") == null) and (index("autopilot:escalated") == null)' | grep -q true || { slot_blocker "admission-$cand" labels-refused GitHub-labels "$csha" "$cand"; continue; }
  # Main moved since it was prepared: the slot merges main itself below (generated-file conflicts are regenerated).
  # Fresh bot findings return to repair before slot admission. Protected diffs
  # wait for exact-head owner approval before occupying the merge slot.
  if [ ! -s "$S/owner-approved-github-$cand" ] && gh pr view "$cand" -R "$R" --json files --jq '[.files[].path] | any(startswith(".github/"))' 2>/dev/null | grep -q true; then
    [ -e "$S/ghwait-$cand" ] || { touch "$S/ghwait-$cand"; log "PR #$cand waits for the owner approval of its .github diff before the merge slot (lesson 152)"; }
    slot_blocker "admission-$cand" owner-approval-wait owner "$csha" "$cand"
    continue
  fi
  # Auto-review PASS must cover this exact head or the verified net diff.
  if [ ! -e "$D/autoreview/PAUSE" ] && [ -n "$csha" ] && ! bash "$D/sup/review.sh" "$cand" --check > /dev/null 2>&1; then
    [ -e "$S/arwait-$cand-$csha" ] || { touch "$S/arwait-$cand-$csha"; log "PR #$cand waits for the auto-review PASS on ${csha:0:8} before the merge slot"; }
    slot_blocker "admission-$cand" review-pass-wait autoreview "$csha" "$cand"
    continue
  fi
  if [ -n "$csha" ] && [ "$(bot_state "$cand" "$csha")" = findings ]; then
    slot_findings_inventory "$cand" "$csha" "$S/findings-$cand-$csha.json" || { log "PR #$cand: findings unreadable; retained in queue"; continue; }
    cfresh=$(jq length "$S/findings-$cand-$csha.json")
    if [ "${cfresh:-0}" -gt 0 ] && ! bash "$D/sup/p2defer.sh" "$cand" "$csha" >> "$D/sup/p2defer.log" 2>&1; then
      { echo "# Why PR #$cand left the queue (early bot review, $(date -u +%FT%TZ))"
        echo "The Codex bot reported findings on head $csha while the PR waited for the merge slot. Fix them; the review threads hold the details."
        echo; echo "## Findings on ${csha:0:8} (verbatim)"
        slot_findings_evidence "$cand" "$csha" "$S/findings-$cand-$csha.json"
      } > "$S/findings-$cand-$csha.md"
      # Use the same sealed, head-bound retryable disposition as the slot.
      pr=$cand
      send_back review "$S/findings-$cand-$csha.md" "$csha" || { slot_blocker "admission-$cand" disposition-pending needs-fix "$csha" "$cand"; continue; }
      slot_clear_blocker "admission-$cand" || exit 1
      continue
    fi
  fi
  python3 "$D/sup/merge_enforcement.py" candidate --pr "$cand" --state "$S" >> "$D/baloot-log.txt" 2>&1 || { slot_blocker "admission-$cand" candidate-enforcement-refused enforcement "$csha" "$cand"; continue; }
  slot_clear_blocker "admission-$cand" || exit 1
  next=$cand; break
done
[ -z "$next" ] && { log "merge slot idle; waiting for a prepared PR"; exit 0; }
W=$(mktemp -d "$D/baloot-runs/merge.XXXX")
. "$D/sup/resource-lifetime.sh"
resource_lease "$W" || exit 1
# Retry one transport failure, retain diagnostics and remove an empty clone.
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
_checkout=$(python3 "$D/sup/merge_slot.py" checkout --pr "$next" --repo "$W/repo" --state "$S" 2>"$W/checkout.err") || { log "PR #$next checkout failed; candidate stays prepared: $(head -c 200 "$W/checkout.err")"; exit 0; }
read -r br _candidate_head <<< "$_checkout"
INTEGRATION_PR=$next
gh pr view "$next" -R "$R" --json title --jq .title > .autopilot/pr-title.txt
gh pr view "$next" -R "$R" --json body --jq .body > .autopilot/pr-body.md
bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || log "npm ci failed (continuing)"  # shared node_modules cache
bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || log "apps/api npm ci failed (continuing)"  # Baloot: verifier/tests need apps/api deps (zod)
python3 "$D/sup/publication_fence.py" "$S" "$next" "$_candidate_head" -- gh pr edit "$next" -R "$R" --remove-label autopilot:prepared > /dev/null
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
    # Never continue with an unpublished local integration after a failed push.
    if pe=$(gpush "$next" -q origin "HEAD:$br" 2>&1); then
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
