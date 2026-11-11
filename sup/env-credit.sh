#!/bin/bash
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
old=$(cat "$f" 2>/dev/null || echo 0); new=$(( old > n ? old - n : 0 ))
printf '%s\n' "$new" > "$f.tmp" && mv "$f.tmp" "$f"
ev="$S/evidence-$pr.md"; [ -s "$ev" ] && cp "$ev" "$S/evidence-$pr.pre-envfix-$(date -u +%m%d%H%M).md"
printf '# Why PR #%s left the queue (checks-infra: pilot environment defect fixed at the root by the supervisor; re-gate this head)\nSupervisor %s: %s\nThe previous evidence described a pilot environment failure, not a PR defect. Re-run the local gate on the current head; if it fails, its fresh output is the evidence for the next round.\n' "$pr" "$(date -u +%FT%TZ)" "$why" > "$ev.tmp" && mv "$ev.tmp" "$ev"
rm -f "$S/nochange-real-$pr"
echo "$(date -u +%FT%TZ) [supervisor] PR #$pr: $n env round(s) credited back ($old -> $new) and evidence set to re-gate: $why" | tee -a /home/khalid/work/baloot-autopilot3/baloot-log.txt
