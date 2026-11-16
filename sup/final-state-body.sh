#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor 2026-11-08 (root fix, #1687 and #1682 kept stale descriptions after merge): build the authoritative "Final state" section
# of a PR from GitHub data and put it at the top of the PR body (replacing an earlier final-state section). Works before or after merge.
# Usage: final-state-body.sh <pr> [<expected head sha>] [--dry-run]
# Deep review 2026-11-08: refuses when the head differs from the expected sha; never writes when the current body cannot be read;
# links only an exact "Claude review PASS at head <sha>" verdict line; checks are judged per workflow by sup/checks-judge.sh.
set -uo pipefail
R=Khalid9814/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state; D=/home/khalid/work/baloot-autopilot3
pr=$1; want=""; dry=""
for a in "${@:2}"; do case "$a" in --dry-run) dry=1 ;; *) want=$a ;; esac; done
info=$(gh pr view "$pr" -R "$R" --json headRefOid,state,mergeCommit,mergedAt,files) || exit 1
head=$(jq -r .headRefOid <<<"$info"); state=$(jq -r .state <<<"$info")
[ -n "$head" ] || exit 1
[ -z "$want" ] || [ "$want" = "$head" ] || { echo "PR #$pr head is ${head:0:8}, expected ${want:0:8}; refusing" >&2; exit 1; }
mc=$(jq -r '.mergeCommit.oid // ""' <<<"$info"); mat=$(jq -r '.mergedAt // ""' <<<"$info")
nfiles=$(gh api "repos/$R/pulls/$pr" --jq .changed_files 2>/dev/null || jq '.files | length' <<<"$info")
file_list=$(gh api "repos/$R/pulls/$pr/files?per_page=100" --paginate --jq '.[].filename' 2>/dev/null)
files=$(printf '%s\n' "$file_list" | sed -n '1,60p' | sed 's/.*/`&`/' | paste -sd, - | sed 's/,/, /g')
cr=$(R=$R bash "$D/sup/checks-judge.sh" "$head") || { echo "checks unreadable" >&2; exit 1; }
total=$(printf '%s\n' "$cr" | grep -c .); ok=$(printf '%s\n' "$cr" | awk -F'\t' 'NF && $3=="success"' | wc -l)
sk=$(printf '%s\n' "$cr" | awk -F'\t' 'NF && ($3=="skipped"||$3=="neutral")' | wc -l)
bad=$(printf '%s\n' "$cr" | awk -F'\t' 'NF && $3!="success" && $3!="skipped" && $3!="neutral" {print "  - " $1 ": " ($3==""?$2:$3) " " $4}')
allc=$(gh api --paginate --slurp "repos/$R/issues/$pr/comments?per_page=100" 2>/dev/null) || { echo "comments unreadable" >&2; exit 1; }
rv=$(jq -r --arg h "$head" '[.[][] | select(.body | test("(?m)^Claude review PASS at head " + $h + "\\b"))] | last | .html_url // empty' <<<"$allc")
pre=$(jq -r --arg h "$head" '[.[][] | select(.body | test("pre-review \\(APPROVE\\) on head `" + $h))] | last | .html_url // empty' <<<"$allc")
rcpt=$(jq -r --arg h "$head" '[.[][] | select(.body | startswith("REVIEWER RECEIPT " + $h))] | last | .html_url // empty' <<<"$allc")
oa=$(awk '{print $2}' "$S/owner-approved-github-$pr" 2>/dev/null)
sec=$(mktemp)
{ echo "<!-- final-state:begin -->"
  echo "## Final state ($( [ "$state" = MERGED ] && echo "merged" || echo "at $(date -u +%FT%TZ)"); generated from GitHub data by the autopilot supervisor)"
  echo
  echo "> Authoritative. Text below this section may describe earlier heads or pre-review states."
  echo
  [ "$state" = MERGED ] && echo "- **Merged** as \`$mc\` at $mat."
  echo "- **Final head:** \`$head\`. All facts below are for this exact head."
  echo "- **Changed files ($nfiles):** $files"
  echo "- **GitHub checks snapshot at body publication (newest run of each workflow, every job):** $ok success, $sk skipped/neutral, $((total - ok - sk)) other, of $total."
  [ "$state" = MERGED ] || echo "  The merge gate re-fetches and judges every final-head check after this body edit and before merging."
  [ -n "$bad" ] && { echo "  Not successful:"; printf '%s\n' "$bad"; }
  [ -n "$pre" ] && echo "- **Codex pre-review APPROVE:** $pre"
  if [ -n "$rv" ]; then echo "- **Independent Claude review PASS:** $rv"; else echo "- **Independent Claude review PASS:** none found for this head"; fi
  [ -n "$rcpt" ] && echo "- **Merge-gate receipt:** $rcpt"
  [ -n "$oa" ] && echo "- **Owner approval of the exact .github diff:** $oa"
  echo "<!-- final-state:end -->"; echo; } > "$sec"
oldraw=$(gh pr view "$pr" -R "$R" --json body --jq .body) || { rm -f "$sec"; echo "body unreadable; not writing" >&2; exit 1; }
if grep -q '^<!-- final-state:begin -->' <<<"$oldraw" && ! grep -q '^<!-- final-state:end -->' <<<"$oldraw"; then rm -f "$sec"; echo "unbalanced markers" >&2; exit 1; fi
old=$(printf '%s\n' "$oldraw" | awk '/^<!-- final-state:begin -->/{skip=1} !skip{print} /^<!-- final-state:end -->/{skip=0}')
new=$(mktemp); { cat "$sec"; printf '%s\n' "$old"; } > "$new"
rc=0
if [ -n "$dry" ]; then cat "$sec"; else gh pr edit "$pr" -R "$R" --body-file "$new" > /dev/null && echo "PR #$pr final-state section written (head ${head:0:8})" || rc=1; fi
rm -f "$sec" "$new"; exit $rc
