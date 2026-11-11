#!/bin/bash
# Lesson 173: the ONLY way to append a standing lesson. Appends the next numbered lesson and triggers ap3-sync at once,
# so khalidWorks and sknana never differ on rules/standing-lessons.md (a hand append after a sync raised a CRIT hash mismatch).
# Usage: sup/add-lesson.sh "<lesson text without number>"
set -euo pipefail
D=/home/khalid/work/baloot-autopilot3; F=$D/rules/standing-lessons.md; txt=${1:?lesson text}
# Lesson 247: a numeric-only text or a second argument means the caller passed "<n> <text>" (lessons 212-246 were saved as their own numbers); refuse.
[ $# -eq 1 ] || { echo "usage: add-lesson.sh \"<text>\" (exactly one argument; the number is assigned automatically)" >&2; exit 2; }
[[ "$txt" =~ ^[0-9[:space:]]+$ || ${#txt} -lt 40 ]] && { echo "lesson text too short or numeric-only; refusing" >&2; exit 2; }
# This stable lock survives atomic publication. Allocation, validation, append
# and command publication are one transaction for every supported writer.
exec 9> "$F.lock"; flock -w 30 9 || { echo "lesson append busy; nothing changed" >&2; exit 1; }
inventory() {
  awk -v expected="${2:-}" '/^[0-9]+\./ {
    number=$0; sub(/\..*/, "", number); number+=0
    if (number<=top) { bad=1; exit }
    top=number
  } END { if (bad || (expected!="" && top!=expected)) exit 1 }' "$1"
}
inventory "$F" || { echo "lesson inventory has duplicate/out-of-order numbers; nothing changed" >&2; exit 1; }
n=$(grep -oE '^[0-9]+\.' "$F" | tr -d . | sort -n | tail -1); n=$((n + 1))
lesson_tmp=; command_tmp=
trap 'rm -f -- "${lesson_tmp:-}" "${command_tmp:-}"' EXIT
lesson_tmp=$(mktemp "$D/rules/.standing-lessons.XXXXXX")
command_tmp=$(mktemp /home/khalid/work/codex-tasks/sknana-cmd/.ap3-sync.XXXXXX)
cp --preserve=mode -- "$F" "$lesson_tmp"
printf '\n%s. %s (%s)\n' "$n" "$txt" "$(date -u +%F)" >> "$lesson_tmp"
inventory "$lesson_tmp" "$n" || { echo "resulting lesson inventory invalid; nothing changed" >&2; exit 1; }
printf 'ap3-sync\n' > "$command_tmp"
mv -f -- "$lesson_tmp" "$F"
# Queue consumers see only complete *.cmd files, after the lesson is installed.
mv -- "$command_tmp" "/home/khalid/work/codex-tasks/sknana-cmd/s$(date +%s%N)-$$.cmd"
echo "lesson $n added; ap3-sync queued"
