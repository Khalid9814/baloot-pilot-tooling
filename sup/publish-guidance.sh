#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# The ONLY way the supervisor publishes guidance (lesson 70): check the draft, then move it into place atomically and log it.
# Usage: sup/publish-guidance.sh <pr> <draft-file>
set -euo pipefail
pr=$1; draft=$2
S=/home/khalid/work/baloot-autopilot3/baloot-state
python3 /home/khalid/work/baloot-autopilot3/sup/guidance-check.py "$pr" "$draft"
exec 7> "$S/.claimlock.mutex"; flock -w 30 7 || exit 1
cp "$draft" "$S/guidance-$pr.md.tmp" && mv "$S/guidance-$pr.md.tmp" "$S/guidance-$pr.md"
echo "$(date -u +%FT%TZ) guidance #$pr published (checked G1-G4) sha=$(sha256sum "$S/guidance-$pr.md" | cut -c1-12)" >> "$S/guidance-publish.log"
echo "published guidance-$pr.md"
