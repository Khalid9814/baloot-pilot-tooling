#!/bin/bash
# Lesson 155: the ONLY way the supervisor lifts autopilot:hold. Removing hold alone can leave a PR with no state label (the merge slot
# strips "prepared" when it frees itself for a held PR) and no slot ever picks it again. Usage: sup/unhold.sh <pr> [prepared|needs-fix]
set -euo pipefail
pr=$1; st=${2:-prepared}; R=Khalid9814/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state
# Lesson 183 (#1706 13:16Z: sknana claimed the PR 20 s after release, before the periodic sync carried the new evidence, and ran a
# counted fix round on stale evidence): when evidence/guidance for the PR changed in the last 10 min, run ap3-sync and wait for
# SYNC-VERIFY OK (max 150 s) BEFORE releasing; no confirmation -> the PR stays held.
if [ -n "$(find "$S" -maxdepth 1 \( -name "evidence-$pr.md" -o -name "guidance-$pr.md" -o -name "owner-continue-$pr" \) -mmin -10 2>/dev/null)" ]; then
  c=/home/khalid/work/codex-tasks/sknana-cmd/u$(date +%s%N); echo ap3-sync > "$c.cmd"
  for _ in $(seq 1 30); do [ -s "$c.out" ] && grep -q 'SYNC-VERIFY OK' "$c.out" && break; sleep 5; done
  grep -q 'SYNC-VERIFY OK' "$c.out" 2>/dev/null || { echo "sync to sknana not confirmed; PR #$pr stays held" >&2; exit 3; }
fi
gh pr edit "$pr" -R "$R" --remove-label autopilot:hold --remove-label autopilot:escalated --add-label "autopilot:$st" > /dev/null
gh pr view "$pr" -R "$R" --json labels --jq '[.labels[].name] | join(",")'
