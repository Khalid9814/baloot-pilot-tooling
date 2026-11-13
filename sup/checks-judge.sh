#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor 2026-11-08 (deep review P1: judging check runs by display name let a failed job in workflow A be hidden by a same-named
# success in workflow B; queued workflow runs with no jobs yet were invisible). Judge per WORKFLOW instead:
#   GitHub Actions: for each (workflow_id, event) take the NEWEST workflow run on <sha>; a run not completed -> "pending";
#   otherwise every job of its latest attempt is reported. Other apps' check runs: require an unambiguous producer/suite/run identity.
# Output TSV: <key> <status> <conclusion> <url>    (key = "<workflow name> / <job name>" or "<app> / <check name>")
# Exit 2 if the GitHub API could not be read (callers must fail closed).
set -uo pipefail
D=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
R=${R:-Khalid9814/baloot-platform}; sha=$1
inventory() {
  gh api "repos/$R/actions/runs?head_sha=$sha&per_page=100" --paginate \
    --jq '.workflow_runs[] | [.id, .workflow_id, .event, .created_at, .status, (.conclusion // ""), .name, .html_url, .run_attempt] | @tsv' 2>/dev/null
}
newest() {
  awk -F'\t' 'NF {k=$2 "/" $3; if (!(k in t) || $4 > t[k]) {t[k]=$4; r[k]=$0}} END {for (k in r) print r[k]}' | sort
}
check_runs=$(gh api "repos/$R/commits/$sha/check-runs?per_page=100&filter=all" --paginate --jq '.check_runs' 2>/dev/null) || exit 2
runs=$(inventory) || exit 2
# Version and repository namespace discard caches populated from filter=latest.
# Isolated tests must never write the operator's normal HOME cache.
jobs_cache=${BALOOT_CHECKS_CACHE:-${PILOT_TEST_ROOT:+$PILOT_TEST_ROOT/checks-cache}}
jobs_cache=${jobs_cache:-$HOME/.cache/baloot-checks}/v4/${R//\//_}
mkdir -p "$jobs_cache" 2>/dev/null || jobs_cache=''
latest=$(printf '%s\n' "$runs" | newest)
while IFS=$'\t' read -r id wf ev ca st co name url attempt; do
  [ -n "${id:-}" ] || continue
  if [ "$st" != completed ]; then printf '%s\t%s\t%s\t%s\n' "$name ($ev) / (workflow run)" "$st" "" "$url"; continue; fi
  [[ "$id" =~ ^[1-9][0-9]*$ && "$attempt" =~ ^[1-9][0-9]*$ ]] || exit 2
  jobs=''
  # A failed-jobs-only rerun may omit successful jobs from earlier attempts.
  # Merge exact attempt inventories, retaining the last observed job by name.
  for ((n=1; n<=attempt; n++)); do
    jf="$jobs_cache/$id-$n.tsv"
    if [ -n "$jobs_cache" ] && [ -f "$jf" ] && [ ! -L "$jf" ]; then part=$(cat "$jf") || exit 2
    else
      part=$(gh api "repos/$R/actions/runs/$id/attempts/$n/jobs?per_page=100" --paginate \
        --jq ".jobs[] | if .run_id != $id or (.run_attempt != null and .run_attempt != $n) then error(\"workflow job attempt identity differs\") else [.name, .status, (.conclusion // \"\"), .html_url, ({job_id:.id,check_id:(if .check_run_url then (.check_run_url|split(\"/\")|last|tonumber) else null end),attempt:$n,started_at:.started_at,completed_at:.completed_at,steps:.steps}|tojson)] | @tsv end" 2>/dev/null) || exit 2
      # Only complete exact-attempt inventories are immutable and cacheable.
      if [ -n "$jobs_cache" ] && [ -n "$part" ] && printf '%s\n' "$part" | awk -F'\t' 'NF!=5 || $2!="completed" {bad=1} END {exit bad}'; then
        tmp=$(mktemp "$jobs_cache/.jobs-XXXXXX") && { printf '%s' "$part" > "$tmp" && mv -f "$tmp" "$jf"; rm -f "$tmp"; }
      fi
    fi
    jobs+=$'\n'"$part"
  done
  history=$(printf '%s\n' "$runs" | jq -Rsc --arg wf "$wf" --arg ev "$ev" '[split("\n")[] | select(length>0) | split("\t") | select(.[1]==$wf and .[2]==$ev) | {id:(.[0]|tonumber),attempt:(.[8]|tonumber),conclusion:.[5]}]') || exit 2
  # Check output can exceed execve's per-argument limit. Pass the unchanged
  # paginated inventory on a descriptor while stdin carries the job rows.
  jobs=$(printf '%s\n' "$jobs" | python3 "$D/ci_contract.py" project --head "$sha" --run "$id" --workflow "$wf" --attempt "$attempt" --created "$ca" --history "$history" --check-runs-file /dev/fd/3 3<<< "$check_runs") || exit 2
  if [ -z "$jobs" ]; then printf '%s\t%s\t%s\t%s\n' "$name ($ev) / (no jobs)" completed "$co" "$url"; continue; fi
  printf '%s\n' "$jobs" | awk -F'\t' -v p="$name ($ev) / " 'NF {print p $1 "\t" $2 "\t" $3 "\t" $4 "\t" $5}'
done <<< "$latest"
# One inventory refresh for the entire collection, not one extra call per job.
# A rerun/new replacement observed during collection must be judged next tick.
fresh=$(inventory) || exit 2
[ "$(printf '%s\n' "$fresh" | newest)" = "$latest" ] || exit 2
# External providers do not expose a documented rerun ordering contract here.
# Keep complete producer/suite/run identities until ambiguity is checked. Start
# and completion clocks cannot establish which invocation supersedes another.
other=$(gh api "repos/$R/commits/$sha/check-runs?per_page=100&filter=all" --paginate --jq '.check_runs' 2>/dev/null) || exit 2
printf '%s\n' "$other" | jq -sr '
  if length == 0 or any(.[]; type != "array")
  then error("external check pages unreadable") else . end |
  [ .[][] | select(.app.slug != "github-actions") ] |
  if any(.[]; (.id | type) != "number" or (.app.id | type) != "number" or
      (.check_suite.id | type) != "number" or (.app.slug | type) != "string" or
      (.name | type) != "string" or (.status | type) != "string")
  then error("external check identity unreadable") else . end |
  group_by([.app.id, .name]) |
  # Lesson 351: several attempts of one external check (Vercel posts "Preview Comments" twice) are ambiguous only
  # when they DISAGREE; identical status+conclusion across every attempt is one unambiguous outcome. Disagreeing
  # attempts still fail closed, so a stale success can never hide a newer failure.
  if any(.[]; (map([.status, (.conclusion // "")]) | unique | length) != 1)
  then error("ambiguous external check attempts; explicit producer attempt authority required")
  else .[] | .[0] | [(.app.slug + " / " + .name), .status, (.conclusion // ""), (.html_url // ""), ({provider:.app.slug,head:.check_suite.head_sha,check_id:.id,suite_id:.check_suite.id,app_id:.app.id}|tojson)] | @tsv end
' || exit 2
# Commit statuses are a separate CI transport. Retain each producer/context,
# choosing its newest status (ID breaks equal timestamp ties).
statuses=$(gh api "repos/$R/commits/$sha/statuses?per_page=100" --paginate \
  --jq '.[] | [(.creator.login + " / " + .context), .state, (.target_url // ""), .created_at, .id, .creator.id] | @tsv' 2>/dev/null) || exit 2
printf '%s\n' "$statuses" | awk -F'\t' -v head="$sha" 'NF {
  k=$1; if ($2 == "failure" || $2 == "error") prior_failed[k]=1; if (!(k in stamp) || $4 > stamp[k] || ($4 == stamp[k] && $5+0 > ident[k])) {
    stamp[k]=$4; ident[k]=$5+0; producer[k]=$6; state[k]=$2; url[k]=$3
  }
} END {for (k in state) {
  st="pending"; conclusion="";
  if (state[k] == "success") {st="completed"; conclusion="success"}
  else if (state[k] == "failure" || state[k] == "error") {st="completed"; conclusion="failure"}
  print k "\t" st "\t" conclusion "\t" url[k] "\t{\"provider\":\"commit-status\",\"head\":\"" head "\",\"status_id\":" ident[k] ",\"producer_id\":" (producer[k] ? producer[k] : "null") ",\"prior_status_failure\":" (prior_failed[k] ? "true" : "false") "}"
}}'
exit 0
