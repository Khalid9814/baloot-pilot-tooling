#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 158: explicit supervisor override for a packet whose dry run reported gaps that are already resolved (e.g. stale overlap with a
# closed PR, or a scope adjustment recorded on #1527 after the dry run). Usage: sup/accept-packet.sh <packet> "<reason with #1527 link>"
set -euo pipefail
pk=$1; reason=$2; [ -s "$pk" ] || { echo "no such packet: $pk" >&2; exit 2; }; S=/home/khalid/work/baloot-autopilot3/baloot-state
snapshot=$(mktemp); receipt=
trap 'rm -f -- "$snapshot" "${receipt:-}"' EXIT
cp -- "$pk" "$snapshot"
snapshot_sum=$(sha256sum "$snapshot")
sed -n '1p' "$snapshot" | grep -q '^# PRIORITY TASK' || { echo 'packet must start with # PRIORITY TASK' >&2; exit 3; }
[ ${#reason} -ge 20 ] || { echo "reason too short: name the resolved gaps and the record link" >&2; exit 2; }
# Owner 2026-11-11 DAILY-POLISH F3: the supervisor override never waives the verifier-slice rule (closed-world classification +
# generated/exhaustive negative test in REQUIRED PROPERTIES); sup/verifier-slice-check.py decides, unreadable = refused.
vs=$(/usr/bin/python3 /home/khalid/work/baloot-autopilot3/sup/verifier-slice-check.py "$snapshot" 2>&1) || { echo "refused: $vs" >&2; exit 4; }
case "$vs" in EXEMPT*) echo "$(date -u +%FT%TZ) [accept-packet] $(basename "$pk") $vs (DAILY-POLISH F3 exemption)" >> /home/khalid/work/baloot-autopilot3/baloot-log.txt ;; esac
h=$(bash /home/khalid/work/baloot-autopilot3/sup/packet-hash.sh "$snapshot")
[[ "$h" =~ ^[0-9a-f]{64}$ ]] || { echo 'invalid packet hash' >&2; exit 1; }
mkdir -p "$S/packet-ok"
receipt=$(mktemp "$S/packet-ok/.receipt.XXXXXX")
python3 "${S%/baloot-state}/sup/packet_receipt.py" accept "$S" "$h" "$snapshot" --issued-at "$(date -u +%FT%TZ)" --reason "$reason" > "$receipt"
cmp -s -- "$pk" "$snapshot" || { echo 'packet changed during acceptance; retry' >&2; exit 1; }
printf '%s\n' "$snapshot_sum" | sha256sum --check --status || { echo 'acceptance snapshot changed; retry' >&2; exit 1; }
mv -- "$receipt" "$S/packet-ok/$h"
python3 "${S%/baloot-state}/sup/task_terminal.py" "$S" "$snapshot" || exit 1
echo "$(date -u +%FT%TZ) [accept-packet] $(basename "$pk") $h: $reason" >> /home/khalid/work/baloot-autopilot3/baloot-log.txt
echo "receipt $h"
