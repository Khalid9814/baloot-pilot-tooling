# shellcheck shell=bash
# PURPOSE   Export the selected project profile into the calling shell.
# INPUTS    PILOT_PROFILE (default baloot-platform), PILOT_PROFILE_DIR.
# OUTPUTS   Exports every PILOT_* key of the profile; returns 2 and exports
#           nothing when the profile is invalid.
# INVARIANTS Values come from sup/engine/pilot_profile.py, which validates them; nothing is
#           evaluated. Source this file; do not execute it.
pilot_profile_load() {
  local dir out line
  dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd) || return 2
  out=$(python3 -I -B "$dir/pilot_profile.py") || return 2
  while IFS= read -r line; do
    [[ "$line" =~ ^PILOT_[A-Z0-9_]+=[A-Za-z0-9_./@:+-]+$ ]] || return 2
    export "${line%%=*}=${line#*=}"
  done <<< "$out"
}
