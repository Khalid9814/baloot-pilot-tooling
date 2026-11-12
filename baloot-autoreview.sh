#!/bin/bash
# Review mode selector. Cloud carries the current Baloot review contract.
# Local execution remains disabled pending full disposable qualification.
set -uo pipefail
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
# Preview precedes MODE, mkdir, locks and every publishing child.
if [ "$BALOOT2_SHADOW" != 0 ] || [ -n "${DRYRUN:-}" ]; then
  printf '%s\n' 'local review preview: no collection, publication or dispatch'
  exit 0
fi
A=/home/khalid/work/baloot-autopilot3; AR=$A/autoreview
mode=$(cat "$AR/MODE" 2>/dev/null) || mode=
case "$mode" in
  cloud) exec bash "$A/baloot-autoreview-cloud.sh" ;;
  *) printf '%s\n' 'REVIEW_CONFIGURATION_ERROR: autoreview/MODE must be cloud; local review is disabled until the Baloot contract is qualified.' >&2; exit 2 ;;
esac
