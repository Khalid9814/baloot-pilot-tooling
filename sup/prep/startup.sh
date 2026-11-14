. "$PREP_SOURCE_ROOT/gate.sh"
# Preserve the existing executor; local_gate below adds an exact execution receipt.
eval "$(declare -f local_gate | sed '1s/local_gate/prep_local_gate/')"
# Lesson 204 (owner 2026-11-10 «طبقه»): one review batch per head (pre-review + Luna + cloud auto-review + Codex bot in parallel, ONE fix round).
. "$PREP_SOURCE_ROOT/sup/review-batch.sh"
ATTEMPT_ID=$(python3 -c 'import uuid; print(uuid.uuid4().hex)')
log() { echo "$(date -u +%FT%TZ) [prep$SLOT] $* attempt=${ATTEMPT_ID}" >> "$LOG"; }
# Baloot port: initialize private state and run roots before claiming a PR or creating a worktree.
mkdir -p "$S" "$D/baloot-runs" "$S/claims"
SHADOW_LOG=$LOG; export SHADOW_LOG
. "$PREP_SOURCE_ROOT/sup/shadow.sh"
# Polish fix 6 (lesson 188): GraphQL budget guard. The budget (5000/h) is shared with the Aqar pilot; below 500 left, prep slots do
# not start a new round (the merge slot and running rounds continue), so clones and merges never fail on an exhausted budget.
_rlf=/tmp/ghcache-$(id -u)/graphql-remaining; mkdir -p "${_rlf%/*}"
if [ ! -s "$_rlf" ] || [ $(( $(date +%s) - $(stat -c %Y "$_rlf") )) -ge 60 ]; then
  command gh api graphql -f query='{rateLimit{remaining resetAt}}' --jq '.data.rateLimit.remaining' > "$_rlf.$$" 2>/dev/null && [ -s "$_rlf.$$" ] && mv -f "$_rlf.$$" "$_rlf" || rm -f "$_rlf.$$"
fi
_rl=$(cat "$_rlf" 2>/dev/null | tr -dc 0-9)
if [ -n "$_rl" ] && [ "$_rl" -lt 500 ]; then log "GraphQL budget low ($_rl left); not starting a new round (lesson 188)"; exit 0; fi
