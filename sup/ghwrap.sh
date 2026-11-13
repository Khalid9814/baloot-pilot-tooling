# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 177 (owner 2026-11-10 «خفف استخدام gh»; the GraphQL budget is shared with the Aqar pilot on the same account):
# _gh_call is the single gh entry point of the pilot. It (1) counts every call in baloot-state/gh-calls.log (lesson 174) and
# (2) serves READ-ONLY calls (pr list/view/checks, issue list, run list/view, api GET) from a per-host cache shared by all slots
# for GH_CACHE_TTL seconds (default 60; terminal MERGED/CLOSED states 3600). Any write call clears the whole cache first, so a slot never reads its own stale state.
# GH_NOCACHE=1 (the merge slot, and fresh-before-claim checks) always asks GitHub.
_gh_state_from_snapshot() {  # lesson 179: "pr view N --json state -q .state" answered from ONE shared list of all PR states
  local n=$1 d=/tmp/ghcache-$(id -u) snap now st
  snap=$d/pr-states; now=$(date +%s)
  if [ ! -s "$snap" ] || [ $(( now - $(stat -c %Y "$snap" 2>/dev/null || echo 0) )) -ge "${GH_CACHE_TTL:-60}" ]; then
    mkdir -p "$d"
    printf '%s %s %s %s %s\n' "$now" "${BALOOT_HOST:-khalidWorks}" "${GH_ROLE:-?}/state-snapshot" pr "list --json=number,state" >> /home/khalid/work/baloot-autopilot3/baloot-state/gh-calls.log 2>/dev/null
    command gh pr list -R Khalid9814/baloot-platform --state all --limit 400 --json number,state --jq '.[] | "\(.number) \(.state)"' > "$snap.$$" 2>/dev/null && [ -s "$snap.$$" ] && mv -f "$snap.$$" "$snap" || { rm -f "$snap.$$"; return 1; }
  fi
  st=$(awk -v p="$n" '$1==p {print $2}' "$snap"); [ -n "$st" ] || return 1
  printf '%s\n' "$st"
}
_gh_call() {
  local now ro=0 key f d=/tmp/ghcache-$(id -u) out rc
  now=$(date +%s)
  if [ -z "${GH_NOCACHE:-}" ] && [ "${1:-}" = pr ] && [ "${2:-}" = view ] && [[ "${3:-}" =~ ^[0-9]+$ ]] \
     && [[ " $* " =~ [[:space:]]--json[[:space:]]state[[:space:]] ]] && [[ " $* " =~ [[:space:]](-q|--jq)[[:space:]]\.state[[:space:]] ]] \
     && [[ " $* " =~ [[:space:]](-R|--repo)[[:space:]]Khalid9814/baloot-platform[[:space:]] ]]; then
    _gh_state_from_snapshot "$3" && return 0
  fi
  case "${1:-} ${2:-}" in "pr list"|"pr view"|"pr checks"|"issue list"|"issue view"|"run list"|"run view") ro=1 ;; esac
  if [ "${1:-}" = api ] && ! [[ " $* " =~ [[:space:]](-X|--method)[[:space:]]+(POST|PATCH|PUT|DELETE) ]] \
     && ! [[ " $* " =~ [[:space:]](-f|-F|--field|--raw-field|--input)[[:space:]] ]]; then ro=1; fi
  # head SHAs change on git push (not a gh call, so it cannot clear the cache): never serve them from the cache
  case " $* " in *headRefOid*|*/commits/*|*check-runs*|*statusCheckRollup*) ro=2 ;; esac
  if [ "$ro" = 1 ] && [ -z "${GH_NOCACHE:-}" ]; then
    key=$(printf '%s\0' "$@" | sha1sum | cut -c1-40); f=$d/$key
    # a MERGED/CLOSED state is terminal (queue gates ask it every tick for every gate): keep it an hour; everything else 60 s
    local ttl=${GH_CACHE_TTL:-60}; [ -f "$f" ] && grep -qxE 'MERGED|CLOSED|(MERGED|CLOSED) [0-9a-f]{40}' "$f" 2>/dev/null && ttl=3600
    if [ -f "$f" ] && [ $(( now - $(stat -c %Y "$f" 2>/dev/null || echo 0) )) -lt "$ttl" ]; then
      printf '%s %s %s %s %s cached\n' "$now" "${BALOOT_HOST:-khalidWorks}" "${GH_ROLE:-?}/$(basename "${BASH_SOURCE[2]:-$0}" | sed s/^baloot-snap-.*/main/)" "${1:-}" "${2:-}" >> /home/khalid/work/baloot-autopilot3/baloot-state/gh-calls.log 2>/dev/null
      cat "$f"; return 0
    fi
  fi
  [ "$ro" = 0 ] && rm -rf "$d" 2>/dev/null
  printf '%s %s %s %s %s\n' "$now" "${BALOOT_HOST:-khalidWorks}" "${GH_ROLE:-?}/$(basename "${BASH_SOURCE[2]:-$0}" | sed s/^baloot-snap-.*/main/)" "${1:-}" "${2:-} $(printf '%s' "$*" | grep -oE -- '--json [A-Za-z,]+' | tr ' ' '=')" >> /home/khalid/work/baloot-autopilot3/baloot-state/gh-calls.log 2>/dev/null
  if [ "$ro" = 1 ] && [ -z "${GH_NOCACHE:-}" ]; then
    # lesson 316: rc must be gh's own exit (the old "; echo x" made it always 0, so failed calls were cached and
    # reported as success); a concurrent write call may rm -rf "$d" mid-read: recreate it, never fail on the cache write.
    mkdir -p "$d"; out=$(command gh "$@"; r=$?; echo x; exit "$r"); rc=$?; out=${out%x}
    printf '%s' "$out"
    [ "$rc" = 0 ] && mkdir -p "$d" && { printf '%s' "$out" > "$f.$$" && mv -f "$f.$$" "$f"; } 2>/dev/null
    return "$rc"
  fi
  command gh "$@"
}
export -f _gh_call _gh_state_from_snapshot
