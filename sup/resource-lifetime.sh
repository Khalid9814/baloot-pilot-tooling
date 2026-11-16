# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Source once per run consumer; fd is inherited by its children for their lifetime.
resource_lease() {
  local path=$1 fd lock
  lock=$(python3 "${BASH_SOURCE[0]%/*}/resource_lifetime.py" lock "$path") || return 1
  exec {fd}>>"$lock" || return 1
  flock -s -w 30 "$fd" || return 1
  [ -d "$path" ] && [ ! -L "$path" ] || return 1
  if [ "${2:-}" = owner ]; then
    python3 - "$path" <<'OWN'
import json,os,sys
from pathlib import Path
p=Path(sys.argv[1]);(p/'.resource-owner.json').write_text(json.dumps(dict(version=1,path=str(p.absolute()),uid=os.getuid())))
OWN
  fi
  RESOURCE_LEASE_LAST_FD=$fd
  RESOURCE_LEASE_FDS+=("$fd")
  export PILOT_RESOURCE_FDS="${PILOT_RESOURCE_FDS:+$PILOT_RESOURCE_FDS,}$fd"
}
resource_release() {
  local fd=$1 entry next="" released=$1
  [[ "$fd" =~ ^[0-9]+$ ]] || return 1
  exec {fd}>&-
  IFS=',' read -ra entries <<< "${PILOT_RESOURCE_FDS:-}"
  for entry in "${entries[@]}"; do [ "$entry" = "$released" ] || next="${next:+$next,}$entry"; done
  export PILOT_RESOURCE_FDS=$next
}
resource_evidence_leases() {
  local evidence=$1 runs=$2 path
  [ -s "$evidence" ] || return 0
  grep -Fq "$runs/" "$evidence" || return 0
  while IFS= read -r path; do resource_lease "$path" || return 1; done < <(
    python3 - "$evidence" "$runs" <<'EVIDENCE_RUNS'
import re,sys
from pathlib import Path
root=str(Path(sys.argv[2]).absolute())
for value in sorted(set(re.findall(re.escape(root)+r'/[A-Za-z0-9._-]+',Path(sys.argv[1]).read_text()))):print(value)
EVIDENCE_RUNS
  )
}
