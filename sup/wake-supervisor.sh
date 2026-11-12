#!/bin/bash
# Owner 2026-11-08 («التصعيد خله يرسلك مباشرة بدل ما ينتظرك تصحى»): push an escalation / CRIT alert straight into the Baloot
# supervisor's Claude Code cloud session (same mechanism the cloud reviewer dispatch uses: claude -p ... --cloud <session>).
# Usage: wake-supervisor.sh <dedupe-key> <message>. Sends each key at most once per 30 min. Never blocks the caller for long.
set -uo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); S=$A/baloot-state
SID=$(cat "$S/supervisor-session" 2>/dev/null)
[ -n "$SID" ] || { echo 'supervisor session missing; wake remains pending' >&2; exit 1; }
key=$(printf '%s' "${1:-x}" | tr -c 'A-Za-z0-9._-' '_'); msg=${2:-}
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
