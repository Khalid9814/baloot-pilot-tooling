#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 133 (owner 2026-11-09 «معتمد مقدما ... اهم شي الشغل لا يوقف», #1527 c6752790322): a bounded owner PRE-approval of .github diffs.
# baloot-state/owner-preapproved-github.tsv: CODE <TAB> comma-separated allowed .github paths <TAB> approval link.
# For each open PR whose title carries "(CODE)" and whose changed .github paths are ALL in CODE's list, record the approval of the
# current head's exact diff through sup/approve-github.sh (the only recorder, lesson 94). Anything outside the list is left for the owner.
set -uo pipefail
D=/home/khalid/work/baloot-autopilot3; S=$D/baloot-state; R=Khalid9814/baloot-platform; repo=/home/khalid/work/baloot-platform
T=$S/owner-preapproved-github.tsv
[ -s "$T" ] || exit 0
gh pr list -R "$R" --state open --limit 100 --json number,title,headRefOid -q '.[]|"\(.number)\t\(.headRefOid)\t\(.title)"' 2>/dev/null |
while IFS=$'\t' read -r pr head title; do
  while IFS=$'\t' read -r code allowed link; do
    [ -n "$code" ] && [ "${code:0:1}" != "#" ] || continue
    case "$title" in *"($code)"*) ;; *) continue ;; esac
    git -C "$repo" fetch -q origin main "pull/$pr/head:refs/remotes/pr/$pr" 2>/dev/null || continue
    [ "$(git -C "$repo" rev-parse "pr/$pr")" = "$head" ] || continue
    changed=$(git -C "$repo" diff --name-only origin/main..."pr/$pr" -- .github)
    [ -n "$changed" ] || continue
    bad=""; for p in $changed; do case ",$allowed," in *",$p,"*) ;; *) bad="$bad $p" ;; esac; done
    if [ -n "$bad" ]; then
      echo "$(date -u +%FT%TZ) [preapproved-github] PR #$pr ($code): .github paths outside the owner pre-approval:$bad -> owner must approve" >> "$D/baloot-log.txt"
      continue
    fi
    h=$(git -C "$repo" diff --full-index origin/main..."pr/$pr" -- .github | sha256sum | cut -d" " -f1)
    [ "$(cut -d' ' -f1 "$S/owner-approved-github-$pr" 2>/dev/null)" = "$h" ] && continue
    if out=$(bash "$D/sup/approve-github.sh" "$pr" "$head" "$link" 2>&1); then
      echo "$(date -u +%FT%TZ) [preapproved-github] PR #$pr ($code): $out (owner pre-approval)" >> "$D/baloot-log.txt"
    fi
  done < "$T"
done
exit 0
