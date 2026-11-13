# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Source in the host shell so Git calls use that shell's qualified boundary.
pilot_patch_id() {
  local patch pid
  patch=$(git diff "$@") || { echo 'review diff failed; refusing' >&2; return 1; }
  [ -n "$patch" ] || { echo 'empty review diff; refusing' >&2; return 1; }
  pid=$(set -o pipefail; printf '%s\n' "$patch" | git patch-id --stable | cut -d' ' -f1) || return 1
  [[ "$pid" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] || { echo 'invalid or empty patch-id; refusing' >&2; return 1; }
  printf '%s\n' "$pid"
}
