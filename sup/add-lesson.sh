#!/bin/bash
# Lesson 173: the ONLY way to append a standing lesson. Appends the next numbered lesson and triggers ap3-sync at once,
# so khalidWorks and sknana never differ on rules/standing-lessons.md (a hand append after a sync raised a CRIT hash mismatch).
# Usage: sup/add-lesson.sh "<lesson text without number>"
set -euo pipefail
D=/home/khalid/work/baloot-autopilot3; F=$D/rules/standing-lessons.md; txt=${1:?lesson text}
# Lesson 247: a numeric-only text or a second argument means the caller passed "<n> <text>" (lessons 212-246 were saved as their own numbers); refuse.
[ $# -eq 1 ] || { echo "usage: add-lesson.sh \"<text>\" (exactly one argument; the number is assigned automatically)" >&2; exit 2; }
[[ "$txt" =~ ^[0-9[:space:]]+$ || ${#txt} -lt 40 ]] && { echo "lesson text too short or numeric-only; refusing" >&2; exit 2; }
n=$(grep -oE '^[0-9]+\.' "$F" | tr -d . | sort -n | tail -1); n=$((n + 1))
printf '\n%s. %s (%s)\n' "$n" "$txt" "$(date -u +%F)" >> "$F"
echo ap3-sync > /home/khalid/work/codex-tasks/sknana-cmd/s$(date +%s%N).cmd
echo "lesson $n added; ap3-sync queued"
