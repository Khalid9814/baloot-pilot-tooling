#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 156 (#1696: owner approved the .github diff at e8a0ef21; the merge slot merged main into the PR and the full-index sha256 changed
# only because the BASE blob of ci-ready.yml moved — the approved added/removed lines were byte-identical). The approval stays bound to the
# exact changed lines: when an approved PR's head moves and its +/- lines (excluding headers) hash to the same value as at approval time,
# re-record the approval for the new head via approve-github.sh with an explicit "rebased, lines identical" link. Any changed line -> no re-record
# (the owner must approve again). Run by the merge slot before choosing (next to preapproved-github.sh).
set -uo pipefail
D=/home/khalid/work/baloot-autopilot3; S=$D/baloot-state; R=Khalid9814/baloot-platform; repo=/home/khalid/work/baloot-platform
# Lesson 215 (v36 review P2-3): the carried approval must bind paths and context, not only +/- lines, and the head may have moved only by
# base merges. lines_hash = sha256 of the .github diff minus its "index" lines (paths, hunk headers, context, +/- kept) + ":" + sha256 of the
# list of NON-merge commits that touch .github. A legacy one-field .lines file never matches -> the owner approves again (fail closed).
lines_hash() {
  local a b
  a=$(git -C "$repo" diff origin/main..."pr/$1" -- .github | grep -v '^index ' | sha256sum | cut -d' ' -f1)
  b=$(git -C "$repo" log --no-merges --format=%H origin/main.."pr/$1" -- .github | sort | sha256sum | cut -d' ' -f1)
  echo "$a:$b"
}
# Lesson 176 (gh-calls.log: this loop made one "gh pr view" per approval file per merge tick, ~5 calls/min, mostly for long-merged
# PRs): ONE "gh pr list" gives every open PR's head; approval files of closed PRs are skipped without any API call.
OPEN=$(gh pr list -R "$R" --state open --limit 200 --json number,headRefOid --jq '.[] | "\(.number) \(.headRefOid)"' 2>/dev/null) || exit 0
for f in "$S"/owner-approved-github-[0-9]*; do
  case "$f" in *.prev-*|*.lines) continue ;; esac
  pr=${f##*-}; [ -s "$f" ] || continue
  head=$(printf '%s\n' "$OPEN" | awk -v p="$pr" '$1==p {print $2}'); [ -n "$head" ] || continue
  git -C "$repo" fetch -q origin main "pull/$pr/head:refs/remotes/pr/$pr" 2>/dev/null || continue
  full=$(git -C "$repo" diff --full-index origin/main..."pr/$pr" -- .github | sha256sum | cut -d' ' -f1)
  lh=$(lines_hash "$pr")
  rec=$(cut -d' ' -f1 "$f"); link=$(cut -d' ' -f2- "$f")
  if [ "$full" = "$rec" ]; then
    [ -s "$f.lines" ] || echo "$lh" > "$f.lines"   # remember the approved lines for later base moves
    continue
  fi
  [ -s "$f.lines" ] && [ "$(cat "$f.lines")" = "$lh" ] || continue
  # Lesson 214: the link stays exactly "ledger:<ts>" (approve-github.sh looks the ts up); the owner's line names the ORIGINAL diff sha,
  # so pass it as REBASED_FROM after the approved +/- lines were proven identical above.
  case "$link" in ledger:20*) link=${link%% *} ;; *) continue ;; esac
  if REBASED_FROM="$rec" bash "$D/sup/approve-github.sh" "$pr" "$head" "$link" > /dev/null 2>&1; then
    echo "$(date -u +%FT%TZ) [rebase-approval] PR #$pr head ${head:0:8}: .github approval re-recorded (base moved, approved +/- lines identical)" >> "$D/baloot-log.txt"
  fi
done
exit 0
