#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Trusted central operator only. Supply a reviewed, retained exact proof; never
# infer a credit from a count, an environment label, or a model JSON verdict.
# Usage: env-credit.sh <pr> <proof.json> <sha256>
set -euo pipefail
pr=${1:?pr}; proof=${2:?reviewed proof}; sha=${3:?proof SHA256}
[[ "$pr" =~ ^[0-9]+$ && "$sha" =~ ^[0-9a-f]{64}$ ]] || exit 2
S=${BALOOT_STATE:-/home/khalid/work/baloot-autopilot3/baloot-state}
exec python3 "$(dirname "$(readlink -f "$0")")/pr_lifecycle.py" --maintenance "$S" "$pr" credit "$proof" "$sha"
