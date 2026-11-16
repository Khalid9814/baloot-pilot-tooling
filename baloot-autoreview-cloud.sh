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
# Resolve from this entry, never from cwd or the mutable runtime state root.
CLOUD_REVIEW_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/sup/cloud_review"
# Check the complete closure before importing helpers or performing any work.
for _cloud_module in candidates claims publication followups collect-results dispatch; do
  if [ ! -f "$CLOUD_REVIEW_DIR/$_cloud_module.sh" ] ||
      [ ! -r "$CLOUD_REVIEW_DIR/$_cloud_module.sh" ] ||
      ! bash -n "$CLOUD_REVIEW_DIR/$_cloud_module.sh"; then
    printf 'cloud review: missing or invalid module: %s\n' "$_cloud_module" >&2
    return 1 2>/dev/null || exit 1
  fi
done
unset _cloud_module
. "$CLOUD_REVIEW_DIR/candidates.sh"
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
# Keep the actual full code origin on the controller. No descriptor is
# forwarded to an external model; Task GO rechecks this kernel READ lease.
CLOUD_CODE_ORIGIN=${CLOUD_REVIEW_DIR%/sup/cloud_review}
exec {CLOUD_TASK_SOURCE_FD}<"$CLOUD_CODE_ORIGIN" || exit 1
flock -s "$CLOUD_TASK_SOURCE_FD" || exit 1
TASK_PRODUCER_SOURCE_FD=$CLOUD_TASK_SOURCE_FD
export TASK_PRODUCER_SOURCE_FD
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

. "$CLOUD_REVIEW_DIR/claims.sh"

. "$CLOUD_REVIEW_DIR/publication.sh"
. "$CLOUD_REVIEW_DIR/followups.sh"

. "$CLOUD_REVIEW_DIR/collect-results.sh"
. "$CLOUD_REVIEW_DIR/dispatch.sh"

exit 0
