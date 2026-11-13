# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Host-shell scope only. Never export functions or alter descendant PATH.
# Live launch sites remain disabled until separate non-author qualification.
# Bind once while sourcing: callers may change directory before invoking git/gh.
# Embed a Bash-quoted literal so no mutable relocation variable is inherited.
_pilot_git_bind() {
  local implementation
  implementation=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P) || return
  printf -v implementation '%q' "$implementation/pilot_git.py"
  eval "git() { nice -n 15 python3 $implementation \"\$@\"; }"
  eval "gh() { nice -n 15 python3 $implementation --gh \"\$@\"; }"
}
_pilot_git_bind
unset -f _pilot_git_bind
