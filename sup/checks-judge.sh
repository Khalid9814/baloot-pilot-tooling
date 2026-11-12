#!/bin/bash
# Supervisor 2026-11-08 (deep review P1: judging check runs by display name let a failed job in workflow A be hidden by a same-named
# success in workflow B; queued workflow runs with no jobs yet were invisible). Judge per WORKFLOW instead:
#   GitHub Actions: for each (workflow_id, event) take the NEWEST workflow run on <sha>; a run not completed -> "pending";
#   otherwise every job of its latest attempt is reported. Other apps' check runs: require an unambiguous producer/suite/run identity.
# Output TSV: <key> <status> <conclusion> <url>    (key = "<workflow name> / <job name>" or "<app> / <check name>")
# Exit 2 if the GitHub API could not be read (callers must fail closed).
set -uo pipefail
R=${R:-Khalid9814/baloot-platform}; sha=$1
runs=$(gh api "repos/$R/actions/runs?head_sha=$sha&per_page=100" --paginate \
  --jq '.workflow_runs[] | [.id, .workflow_id, .event, .created_at, .status, (.conclusion // ""), .name, .html_url, .run_attempt] | @tsv' 2>/dev/null) || exit 2
# Lesson 350: the jobs of a COMPLETED attempt of a workflow run never change (a re-run is a new attempt number).
# Reading them again on every merge/prep tick (about 20 calls per judgement) drained the API budget, so they are
# memoized per run id + attempt. Pending runs and the check-run/status lists are always read fresh.
jobs_cache=$HOME/.cache/baloot-checks; mkdir -p "$jobs_cache" 2>/dev/null
latest=$(printf '%s\n' "$runs" | awk -F'\t' 'NF {k=$2 "/" $3; if (!(k in t) || $4 > t[k]) {t[k]=$4; r[k]=$0}} END {for (k in r) print r[k]}')
while IFS=$'\t' read -r id wf ev ca st co name url attempt; do
  [ -n "${id:-}" ] || continue
  if [ "$st" != completed ]; then printf '%s\t%s\t%s\t%s\n' "$name ($ev) / (workflow run)" "$st" "" "$url"; continue; fi
  jf="$jobs_cache/$id-${attempt:-x}.tsv"
  if [[ "${attempt:-}" =~ ^[0-9]+$ ]] && [ -f "$jf" ] && [ ! -L "$jf" ]; then jobs=$(cat "$jf")
  else
    jobs=$(gh api "repos/$R/actions/runs/$id/jobs?per_page=100&filter=latest" --paginate \
      --jq '.jobs[] | [.name, .status, (.conclusion // ""), .html_url] | @tsv' 2>/dev/null) || exit 2
    # Memoize only a fully completed job list of a known attempt.
    if [[ "${attempt:-}" =~ ^[0-9]+$ ]] && [ -n "$jobs" ] && ! printf '%s\n' "$jobs" | awk -F'\t' 'NF && $2 != "completed" {f=1} END {exit !f}'; then
      printf '%s' "$jobs" > "$jf.$$" && mv -f "$jf.$$" "$jf"
    fi
  fi
  if [ -z "$jobs" ]; then printf '%s\t%s\t%s\t%s\n' "$name ($ev) / (no jobs)" completed "$co" "$url"; continue; fi
  printf '%s\n' "$jobs" | awk -F'\t' -v p="$name ($ev) / " 'NF {print p $1 "\t" $2 "\t" $3 "\t" $4}'
done <<< "$latest"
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
  else .[] | .[0] | [(.app.slug + " / " + .name), .status, (.conclusion // ""), (.html_url // "")] | @tsv end
' || exit 2
# Commit statuses are a separate CI transport. Retain each producer/context,
# choosing its newest status (ID breaks equal timestamp ties).
statuses=$(gh api "repos/$R/commits/$sha/statuses?per_page=100" --paginate \
  --jq '.[] | [(.creator.login + " / " + .context), .state, (.target_url // ""), .created_at, .id] | @tsv' 2>/dev/null) || exit 2
printf '%s\n' "$statuses" | awk -F'\t' 'NF {
  k=$1; if (!(k in stamp) || $4 > stamp[k] || ($4 == stamp[k] && $5+0 > ident[k])) {
    stamp[k]=$4; ident[k]=$5+0; state[k]=$2; url[k]=$3
  }
} END {for (k in state) {
  st="pending"; conclusion="";
  if (state[k] == "success") {st="completed"; conclusion="success"}
  else if (state[k] == "failure" || state[k] == "error") {st="completed"; conclusion="failure"}
  print k "\t" st "\t" conclusion "\t" url[k]
}}'
exit 0
