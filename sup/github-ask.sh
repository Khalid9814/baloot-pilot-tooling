#!/bin/bash
# Owner 2026-11-11 DAILY-POLISH F4: the pilot ASKS (never records) the owner's exact .github approval once a PR is ready for it.
# For each open autopilot PR that changes .github/ and has NO approval recorded for its head (baloot-state/owner-approved-github-<pr>,
# 3rd field = head), when ALL hold on the exact head:  up to date with origin/main (lesson 242) | every reported check completed,
# none failed, every live required context success (same rules as mergegate.sh) | cloud review PASS line for the head + the review
# collector's local record (baloot-state/sup-reviewed)  ->  append ONE ready-to-ask block to codex-tasks/owner-morning-requests.md
# (#pr, head12, diff12, files, +/- counts; diff sha256 computed EXACTLY as sup/approve-github.sh does) and wake the supervisor.
# Once per head (marker baloot-state/github-asked/<pr>-<head>). Only the owner answers; sup/approve-github.sh records it.
# Run every watchdog tick (watchdog.sh). DRYRUN=1 prints the block instead of appending/waking.
set -uo pipefail
# GA_* variables exist only for sup/tests/test_github_ask.py (stub gh, temp repo/state); production uses the defaults.
D=/home/khalid/work/baloot-autopilot3; S=${GA_STATE:-$D/baloot-state}; R=Khalid9814/baloot-platform; repo=${GA_REPO:-/home/khalid/work/baloot-platform}
REQ=${GA_REQ:-/home/khalid/work/codex-tasks/owner-morning-requests.md}; LOG=${GA_LOG:-$D/baloot-log.txt}
CJ=${GA_CHECKS_JUDGE:-$D/sup/checks-judge.sh}; WAKE=${GA_WAKE:-systemd-run --user --collect --quiet bash $D/sup/wake-supervisor.sh}
export PATH=${GA_PATH_PREFIX:+$GA_PATH_PREFIX:}/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
log() { [ -n "${DRYRUN:-}" ] && echo "DRYRUN log: $*" || echo "$(date -u +%FT%TZ) [gh-ask] $*" >> "$LOG"; }
exec 9> "$S/.github-ask.lock"; flock -n 9 || exit 0
mkdir -p "$S/github-asked"
cands=$(gh pr list -R "$R" --state open --label autopilot --limit 100 --json number,headRefOid,files \
  --jq '.[] | select([.files[].path | startswith(".github/")] | any) | "\(.number) \(.headRefOid)"' 2>/dev/null) || exit 0
[ -n "$cands" ] || exit 0
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique' 2>/dev/null)
echo "$REQUIRED" | jq -e 'type=="array" and length>0 and all(.[]; type=="string")' > /dev/null 2>&1 || { log "required contexts unreadable; nothing asked"; exit 0; }
while read -r pr head; do
  [[ "$pr" =~ ^[0-9]+$ && "$head" =~ ^[0-9a-f]{40}$ ]] || continue
  mk="$S/github-asked/$pr-$head"; [ -e "$mk" ] && continue
  [ "$(awk '{print $3; exit}' "$S/owner-approved-github-$pr" 2>/dev/null)" = "$head" ] && continue   # approval already recorded
  git -C "$repo" fetch -q origin main "pull/$pr/head:refs/remotes/pr/$pr" 2>/dev/null || continue
  [ "$(git -C "$repo" rev-parse "pr/$pr")" = "$head" ] || continue
  python3 "$D/sup/merge_slot.py" owner-paths --repo "$repo" --head "$head" || continue
  git -C "$repo" merge-base --is-ancestor origin/main "pr/$pr" || continue                           # behind main: the slot syncs first
  awk -v p="$pr" -v h="$head" '$1==p && $2==h {f=1} END {exit !f}' "$S/sup-reviewed" 2>/dev/null || continue
  gh api "repos/$R/issues/$pr/comments?per_page=100" --paginate --jq '.[].body' 2>/dev/null | python3 -c '
import re, sys
sha = sys.argv[1]; last = None
for m in re.finditer(r"(?m)^Claude review (PASS|CHANGES REQUESTED) at head ([0-9a-f]{40})\b", sys.stdin.read()):
    if m.group(2) == sha: last = m.group(1)
sys.exit(0 if last == "PASS" else 1)' "$head" || continue
  cr=$(R=$R bash "$CJ" "$head") || continue
  [ -n "$cr" ] || continue
  [ "$(printf '%s\n' "$cr" | awk -F'\t' 'NF && $2 != "completed"' | wc -l)" = 0 ] || continue
  [ -z "$(printf '%s\n' "$cr" | awk -F'\t' 'NF && $3 != "success" && $3 != "skipped" && $3 != "neutral"')" ] || continue
  miss=""; while IFS= read -r q; do [ -n "$q" ] || continue
    printf '%s\n' "$cr" | awk -F'\t' -v n="$q" '(substr($1, length($1) - length(n) - 2) == " / " n) && $3 == "success" {f=1} END {exit !f}' || miss="$miss $q"
  done <<< "$(echo "$REQUIRED" | jq -r '.[]')"
  [ -z "$miss" ] || continue
  # exactly sup/approve-github.sh: sha256 of git diff --full-index origin/main...pr/<pr> -- .github
  h=$(git -C "$repo" diff --full-index origin/main..."pr/$pr" -- .github | sha256sum | cut -d" " -f1)
  files=$(git -C "$repo" diff --numstat origin/main..."pr/$pr" -- .github | awk '{printf "%s%s (+%s/-%s)", (NR>1 ? ", " : ""), $3, $1, $2}')
  tot=$(git -C "$repo" diff --numstat origin/main..."pr/$pr" -- .github | awk '{a+=$1; d+=$2} END {printf "+%d/-%d", a, d}')
  ms=$(git -C "$repo" rev-parse origin/main)
  ts=$(date -u +%FT%TZ)
  block="## $ts — .github exact-diff approval: #$pr (auto-asked by the pilot, DAILY-POLISH F4)
- PR #$pr, head $head, .github diff sha256 $h
- Files ($tot): $files
- Ready on this head: up to date with origin/main ${ms:0:12}; every reported check completed with no failure and all required contexts green; cloud review PASS recorded.
- Question to ask: «توافق على تعديل .github في #$pr؟ الرأس ${head:0:12}، بصمة الفرق ${h:0:12}، الملفات: $files ($tot)»
- Re-check head/diff right before asking (any new head voids it). Record the answer as: - <ts> OWNER chat GITHUB-APPROVAL pr=#$pr Question must name #$pr, the head first 12 and the diff first 12 (lesson 229): «…» Answer verbatim: «…», then sup/approve-github.sh $pr ${head:0:12} ledger:<ts>."
  if [ -n "${DRYRUN:-}" ]; then printf 'DRYRUN would append:\n%s\n' "$block"; continue; fi
  python3 "$D/sup/merge_slot.py" reserve --repo "$repo" --state "$S" --pr "$pr" --head "$head" || continue
  printf '%s\n' "$block" >> "$REQ" && touch "$mk"
  log "PR #$pr .github approval question appended to owner-morning-requests.md (head ${head:0:12}, diff ${h:0:12}); supervisor woken"
  $WAKE "ghask-$pr-${head:0:12}" "PR #$pr is up to date, green and cloud-PASS on ${head:0:12}; its .github diff (sha256 ${h:0:12}, $tot) needs the owner exact approval: the ready question is in codex-tasks/owner-morning-requests.md. Ask the owner; never record it yourself." > /dev/null 2>&1 || true
done <<< "$cands"
exit 0
