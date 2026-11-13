#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Owner 2026-11-08 («التصعيد خله يرسلك مباشرة بدل ما ينتظرك تصحى»): push an escalation / CRIT alert straight into the Baloot
# supervisor's Claude Code cloud session (same mechanism the cloud reviewer dispatch uses: claude -p ... --cloud <session>).
# Usage: wake-supervisor.sh <dedupe-key> <message>. Sends each key at most once per 30 min. Never blocks the caller for long.
set -uo pipefail
key_raw=${1:-x}; msg=${2:-}; receipt=; attempt=
if [ "$#" -gt 2 ]; then
  [ "$#" = 6 ] && [ "$3" = --receipt ] && [ "$5" = --attempt ] || exit 2
  receipt=$4; attempt=$6
fi
terminal_receipt() {
  rc=$?
  if [ -n "$receipt" ]; then
    # Only the actual notifier writes terminal completion, never its scheduler.
    python3 - "$receipt" "$attempt" "$key_raw" "$msg" "$rc" <<'PY_RECEIPT'
import hashlib,json,os,sys,tempfile,time
from pathlib import Path
path,attempt,key,message,rc=sys.argv[1:];path=Path(path);rc=int(rc)
status='success' if rc==0 else ('uncertain' if rc in (124,137,143) else 'failure')
fd,tmp=tempfile.mkstemp(prefix='.wake-receipt-',dir=path.parent)
try:
    with os.fdopen(fd,'w') as f:
        json.dump(dict(attempt=attempt,key=key,message_sha256=hashlib.sha256(message.encode()).hexdigest(),status=status,completed_at=time.time()),f)
        f.write('\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
    directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(directory)
    finally:os.close(directory)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
PY_RECEIPT
    [ "$?" = 0 ] || rc=1
  fi
  exit "$rc"
}
trap terminal_receipt EXIT
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); S=$A/baloot-state
SID=$(cat "$S/supervisor-session" 2>/dev/null)
[ -n "$SID" ] || { echo 'supervisor session missing; wake remains pending' >&2; exit 1; }
key=$(printf '%s' "$key_raw" | tr -c 'A-Za-z0-9._-' '_')
mkdir -p "$S/wake" || exit 1; f="$S/wake/$key"
# The watchdog channel has a 25 s outer deadline. Leave room for cleanup and
# lock acquisition; a timeout is uncertain delivery and never an acknowledgement.
budget=${WAKE_TIMEOUT:-20}
[[ "$budget" =~ ^([1-9]|1[0-9]|20)$ ]] || { echo 'invalid wake deadline' >&2; exit 2; }
exec 9>"$f.lock"; flock -w 1 9 || exit 1
message_hash=$(printf '%s' "$msg" | sha256sum | cut -d' ' -f1) || exit 1
if [ -n "$(find "$f" -type f -mmin -30 2>/dev/null)" ] &&
   [ "$(cat "$f" 2>/dev/null)" = "$message_hash" ]; then exit 0; fi
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
body="PILOT ALERT (sent by the Baloot autopilot on khalidWorks, $(date -u +%FT%TZ)): $msg
Act now per SUPERVISOR_RULES R57-R62 (classify env vs code, root fix + rule), then reply to the owner in short Arabic."
timeout --kill-after=2 "$budget" claude -p "$body" --cloud "$SID" < /dev/null >> "$S/wake/wake.log" 2>&1; rc=$?
if [ "$rc" = 0 ]; then
  stamp=$(mktemp "$S/wake/.delivered.XXXXXX") || exit 1
  printf '%s\n' "$message_hash" > "$stamp" && mv -- "$stamp" "$f" || { rm -f -- "$stamp"; exit 1; }
  echo "$(date -u +%FT%TZ) [wake] supervisor notified: $key (rc=$rc)" >> "$A/baloot-log.txt"
else
  echo "$(date -u +%FT%TZ) [wake] FAILED/UNCERTAIN supervisor delivery: $key (rc=$rc); retry pending" >> "$A/baloot-log.txt"
fi
exit "$rc"
