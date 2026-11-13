#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 201 (2026-11-10, #1710): fix rounds spent on a PILOT environment defect that the supervisor confirmed and fixed at the
# root (missing Prisma generate, stale sknana conductor) are not PR rounds; they must not consume the PR's 5-round split budget.
# Lesson 208 (2026-11-10, #1710 round 4 after lesson 206): crediting rounds is not enough. The PR's evidence still described the
# env failure as a real test failure, so the next round ran Codex on a defect that no longer existed, made no change, and
# escalated (lesson 92). After an ENV root fix, the evidence is replaced by a re-gate marker ('checks-infra'), so the next
# claim re-runs the local gate on the current head without a Codex round. Fresh gate output then becomes the evidence.
# Usage: sup/env-credit.sh <pr> <rounds> "<lesson/reason>"   (supervisor only; every credit is logged)
set -euo pipefail
pr=${1:?pr}; n=${2:?rounds}; why=${3:?reason}
[[ "$pr" =~ ^[0-9]+$ && "$n" =~ ^[1-9]$ ]] || { echo "bad args" >&2; exit 2; }
S=/home/khalid/work/baloot-autopilot3/baloot-state; f="$S/fixcount-$pr"
# Share the central claim mutex. A round retains its claim for its whole
# lifetime on either host; do not edit its cached count/evidence underneath it.
exec 7>"$S/.claimlock.mutex"
flock -w 30 7 || { echo "claim accounting busy; credit deferred" >&2; exit 1; }
if [ -e "$S/claimlock-$pr" ] || [ -e "$S/working-$pr" ] || grep -qx "$pr" "$S/sknana-working.txt" 2>/dev/null; then
  echo "PR #$pr has an active or unresolved worker; credit deferred" >&2; exit 1
fi
# Preserve archived incidents. Credit resumes only after a later chained owner
# answer explicitly continues that incident; marker presence is not authority.
python3 - "$S" "$pr" "${S%/baloot-state}/sup" <<'PY_CONTINUE' || exit 1
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked
apply_locked(sys.argv[1],int(sys.argv[2]),'check',persist_migration=False)
from pathlib import Path
state=Path(sys.argv[1]);pr=int(sys.argv[2]);checkpoint=state/f'ESCALATE-{pr}'
if checkpoint.is_file() and 'split-checkpoint' in checkpoint.read_text():
    from owner_continuation import verify_grant
    verify_grant(state,pr,int((state/f'fixcount-{pr}').read_text()),int((state/'fix-round-limit').read_text()) if (state/'fix-round-limit').exists() else 5)
PY_CONTINUE

counts=$(python3 - "$f" "$n" <<'PY_COUNTER'
import re
import sys
from pathlib import Path
path = Path(sys.argv[1])
try:
    raw = path.read_text().strip() if path.exists() else '0'
    if not re.fullmatch(r'[0-9]{1,10}', raw):
        raise ValueError('expected bounded nonnegative decimal')
    old = int(raw, 10)
    if old > 2147483647:raise ValueError('counter exceeds supported range')
    print(old, max(0, old-int(sys.argv[2], 10)))
except (OSError, ValueError) as error:
    sys.exit('invalid fix counter; no credit: '+str(error))
PY_COUNTER
) || exit 1
read -r old new <<< "$counts"
printf '%s\n' "$new" > "$f.tmp" && mv "$f.tmp" "$f"
ev="$S/evidence-$pr.md"; [ -s "$ev" ] && cp "$ev" "$S/evidence-$pr.pre-envfix-$(date -u +%m%d%H%M).md"
printf '# Why PR #%s left the queue (checks-infra: pilot environment defect fixed at the root by the supervisor; re-gate this head)\nSupervisor %s: %s\nThe previous evidence described a pilot environment failure, not a PR defect. Re-run the local gate on the current head; if it fails, its fresh output is the evidence for the next round.\n' "$pr" "$(date -u +%FT%TZ)" "$why" > "$ev.tmp" && mv "$ev.tmp" "$ev"
rm -f "$S/nochange-real-$pr"
echo "$(date -u +%FT%TZ) [supervisor] PR #$pr: $n env round(s) credited back ($old -> $new) and evidence set to re-gate: $why" | tee -a /home/khalid/work/baloot-autopilot3/baloot-log.txt
