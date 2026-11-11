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
  _gh_call "$@"
}
git() {
  if [ "${BALOOT2_SHADOW:-1}" = 1 ] && [ "${1:-}" = push ]; then shadow_write "SHADOW git $*"; return 0; fi
  command git "$@"
}
