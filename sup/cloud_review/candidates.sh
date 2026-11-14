review_input() { # Disposition identity excludes labels changed by collection itself.
  if declare -F resource_evidence_leases >/dev/null; then resource_evidence_leases "$S/evidence-$1.md" "$A/baloot-runs" || return 1; fi
  python3 "$A/sup/review_contract.py" snapshot --state "$S" --pr "$1"
}


# Current acceptance conditions are shared by collection, pending and shortcut paths.
review_pass_ready() {
  local bot threads
  bot=$( ( . "$A/mergegate.sh" > /dev/null 2>&1; GH_NOCACHE=1 bot_state "$1" "$2" ) 2>/dev/null ) || return 1
  [ "$bot" = clean ] || [ "$bot" = findings ] || return 1
  threads=$(GH_NOCACHE=1 gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$1" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null) || return 1
  [ "$threads" = 0 ]
}

review_candidates() {
  local rows slotrow
  rows=$(gh api "repos/$R/pulls?state=open&per_page=100" --paginate --jq '.[]|"\(.number) \(.head.sha) \([.labels[].name]|join(","))"') || return 1
  if [[ "${slot:-}" =~ ^[0-9]+$ ]]; then
    slotrow=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$slot" --jq 'select(.state == "open") | "\(.number) \(.head.sha) \([.labels[].name]|join(","))"') || return 1
    [ -z "$slotrow" ] || rows=$(printf '%s\n%s\n' "$slotrow" "$rows" | awk '!seen[$1]++')
  fi
  printf '%s\n' "$rows"
}

