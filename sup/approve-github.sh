#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 94: the ONLY way to record an owner approval of a PR's exact .github diff.
# Usage: sup/approve-github.sh <pr> <expected-head-sha-prefix> <approval-link>
# Writes baloot-state/owner-approved-github-<pr> = "<sha256 of git diff --full-index origin/main...HEAD -- .github> <link>"
# (the exact format mergegate.sh compares; patch-id is NOT accepted: it ignores whitespace and YAML indentation is semantic).
set -euo pipefail
pr=$1; want=$2; link=$3
R=Khalid9814/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state
repo=/home/khalid/work/baloot-platform
SUP=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# Serialize recording with the actual merge tick, so no other merge can pass a
# concurrent freshly recorded owner approval between the final guard and PUT.
exec 8> "$S/../.baloot.lock"; flock -w 600 8 || { echo "merge slot busy; approval was not recorded" >&2; exit 1; }
head=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid)
# Lesson 217: the approved head prefix must be >= 12 hex chars (a 1-char prefix matched almost any head).
[[ "$want" =~ ^[0-9a-f]{12,40}$ ]] || { echo "approved head prefix must be 12-40 lowercase hex chars; refusing" >&2; exit 1; }
case "$head" in "$want"*) ;; *) echo "head $head does not match the approved $want; refusing" >&2; exit 1 ;; esac
git -C "$repo" fetch -q origin main "pull/$pr/head:refs/remotes/pr/$pr"
[ "$(git -C "$repo" rev-parse "pr/$pr")" = "$head" ] || { echo "fetched head differs" >&2; exit 1; }
h=$(git -C "$repo" diff --full-index origin/main..."pr/$pr" -- .github | sha256sum | cut -d" " -f1)
# Lesson 242 (2026-11-11, #1714): the owner approved be3005da, which was already behind main; the merge slot synced main 5 min later
# (new head adfb875c) and voided the approval. Ask and record only on a head that already contains origin/main.
git -C "$repo" merge-base --is-ancestor origin/main "pr/$pr" || { echo "head is behind origin/main: sync the PR with main first, then ask the owner on the new head; refusing" >&2; exit 1; }
# Lesson 213 (owner-evidence model 2026-11-10): GitHub comments from the owner account are agent-posted and are NOT owner evidence. The approval
# must be "ledger:<UTC ts>" naming a supervisor-recorded line in codex-tasks/claude-ledger.md that starts "- <ts> OWNER chat" and contains
# "#<pr>", the head prefix and the first 12 hex of this exact .github diff sha256 (shown to the owner before the owner said yes).
L=/home/khalid/work/codex-tasks/claude-ledger.md
case "$link" in ledger:20*) ts=${link#ledger:} ;; *) echo "approval must be ledger:<UTC ts> of an OWNER chat line (lesson 213); refusing" >&2; exit 1 ;; esac
# Lesson 214: after a base move with byte-identical approved +/- lines (sup/rebase-approval.sh), the owner's line names the ORIGINAL
# diff sha and head; REBASED_FROM=<original full sha> makes that the checked value (the head check above still binds the new head).
# Lesson 216: REBASED_FROM is no longer honoured (carry-forward disabled); the owner's line must name THIS head and THIS diff sha.
[ -z "${REBASED_FROM:-}" ] || { echo "REBASED_FROM carry-forward is disabled (lesson 216); a fresh owner chat approval is required" >&2; exit 1; }
_chk=$h; _hd=$want
# Lesson 217: exact "#<pr>" (not a substring: #17 must not match #1714).
# Lesson 218: one parser (sup/ledger-approval-check.sh): fixed fields pr/head/diff (full values) + an unambiguous affirmative answer.
bash /home/khalid/work/baloot-autopilot3/sup/ledger-approval-check.sh "$pr" "$head" "$_chk" "$ts" || { echo "ledger approval check failed; refusing" >&2; exit 1; }
# Lesson 217: the record binds the FULL approved head too ("<diff sha256> <ledger link> <head sha>"); mergegate requires head == merge head.
PYTHONDONTWRITEBYTECODE=1 python3 -B "$SUP/decision_inventory.py" run "$S" -- bash -c 'if [ -e "$1" ]; then cp "$1" "$1.prev-$(date -u +%m%d%H%M)" || exit $?; fi; echo "$2 $3 $4" > "$1.tmp" && mv "$1.tmp" "$1"' _ "$S/owner-approved-github-$pr" "$h" "$link" "$head"
echo "recorded #$pr head ${head:0:8} .github sha256 $h"
