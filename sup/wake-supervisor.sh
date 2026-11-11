#!/bin/bash
# Owner 2026-11-08 («التصعيد خله يرسلك مباشرة بدل ما ينتظرك تصحى»): push an escalation / CRIT alert straight into the Baloot
# supervisor's Claude Code cloud session (same mechanism the cloud reviewer dispatch uses: claude -p ... --cloud <session>).
# Usage: wake-supervisor.sh <dedupe-key> <message>. Sends each key at most once per 30 min. Never blocks the caller for long.
set -uo pipefail
A=/home/khalid/work/baloot-autopilot3; S=$A/baloot-state
SID=$(cat "$S/supervisor-session" 2>/dev/null); [ -n "$SID" ] || exit 0
key=$(printf '%s' "${1:-x}" | tr -c 'A-Za-z0-9._-' '_'); msg=${2:-}
mkdir -p "$S/wake"; f="$S/wake/$key"
[ -n "$(find "$f" -mmin -30 2>/dev/null)" ] && exit 0
touch "$f"
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
body="PILOT ALERT (sent by the Baloot autopilot on khalidWorks, $(date -u +%FT%TZ)): $msg
Act now per SUPERVISOR_RULES R57-R62 (classify env vs code, root fix + rule), then reply to the owner in short Arabic."
timeout 120 claude -p "$body" --cloud "$SID" < /dev/null >> "$S/wake/wake.log" 2>&1; rc=$?
if [ $rc = 0 ] || [ $rc = 124 ]; then  # deep review: a timeout may already have delivered; keep the dedupe stamp
  echo "$(date -u +%FT%TZ) [wake] supervisor notified: $key (rc=$rc)" >> "$A/baloot-log.txt"
else
  echo "$(date -u +%FT%TZ) [wake] FAILED to notify supervisor: $key" >> "$A/baloot-log.txt"; rm -f "$f"
fi
exit 0
