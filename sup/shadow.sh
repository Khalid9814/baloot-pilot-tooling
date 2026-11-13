# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
. /home/khalid/work/baloot-autopilot3/sup/ghwrap.sh
# Baloot port hook: BALOOT2_SHADOW=1 logs and suppresses remote writes and pushes.
shadow_write() {
  printf '%s %s\n' "$(date -u +%FT%TZ)" "$*" >> "${SHADOW_LOG:?SHADOW_LOG must be set}"
}
gh() {
  if [ "${BALOOT2_SHADOW:-1}" = 1 ]; then
    case "${1:-} ${2:-}" in "pr edit"|"pr comment"|"pr create"|"pr merge"|"pr close"|"pr ready"|"pr review") shadow_write "SHADOW gh $*"; return 0 ;; esac
    if [ "${1:-}" = api ] && { [[ " $* " =~ [[:space:]](-X|--method)[[:space:]]+(POST|PATCH|PUT|DELETE) ]] || [[ " $* " =~ [[:space:]](-f|-F)[[:space:]] ]]; }; then shadow_write "SHADOW gh $*"; return 0; fi
  fi
  # Apply the deadline after composing shadow and cache wrappers, including the
  # cache's snapshot fallback. timeout preserves every completed command status.
  export -f _gh_call
  timeout --kill-after=5 "${GH_TIMEOUT_SECONDS:-120}" bash -c '_gh_call "$@"' gh "$@"
}
git() {
  if [ "${BALOOT2_SHADOW:-1}" = 1 ] && [ "${1:-}" = push ]; then shadow_write "SHADOW git $*"; return 0; fi
  command git "$@"
}
