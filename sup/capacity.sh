#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 113 (Aqar addendum items 15b/16: measure before assuming): run each whole-project Node step on a clean main checkout under
# the CI heap ceiling (NODE_OPTIONS=--max-old-space-size=$CAP, CI ubicloud-standard-2 = 8 GB RAM, Node default heap ~2 GB) with
# /usr/bin/time -v, and record peak RSS per step in baloot-state/capacity.tsv. A step that fails under the cap, or peaks above 80% of
# it, writes ESCALATE-capacity-<step>-<day> once a day with the numbers. Usage: capacity.sh <repo-dir> <main-sha>
set -u
repo=$1; sha=$2; CAP=${BALOOT_CI_HEAP_MB:-1900}
S=/home/khalid/work/baloot-autopilot3/baloot-state; out="$S/capacity.tsv"; day=$(date -u +%m%d)
cd "$repo" || exit 1
# Lesson 120: build the workspace packages first (build:api needs them), and never pass NODE_OPTIONS to typecheck:specs: the repo's
# compiler refuses non-default heap options ("compiler requires default heap options"), so it is measured at CI's default heap.
npm run -s build:game-protocol > /dev/null 2>&1; npm run -s build:rule-engine > /dev/null 2>&1
for step in lint "--prefix apps/api run typecheck:specs" "run build:api" "run typecheck --if-present"; do
  name=$(printf '%s' "$step" | sed 's/--prefix apps\/api run //; s/run //; s/ --if-present//; s/[^a-z0-9:-]//g')
  case "$step" in lint) cmd="npm run -s lint" ;; *) cmd="npm $step" ;; esac
  t0=$(date +%s)
  _no="--max-old-space-size=$CAP"; case "$name" in typecheck:specs) _no="" ;; esac
  NODE_OPTIONS="$_no" /usr/bin/time -v bash -c "$cmd" > /tmp/cap-$$.out 2> /tmp/cap-$$.err; rc=$?
  kb=$(grep -m1 'Maximum resident set size' /tmp/cap-$$.err | grep -oE '[0-9]+$'); mb=$(( ${kb:-0} / 1024 ))
  oom=0; grep -qiE 'heap out of memory|Allocation failed|JavaScript heap' /tmp/cap-$$.out /tmp/cap-$$.err && oom=1
  printf '%s\t%s\t%s\trc=%s\tpeak_mb=%s\tcap_mb=%s\toom=%s\tsec=%s\n' "$(date -u +%FT%TZ)" "${sha:0:8}" "$name" "$rc" "$mb" "$CAP" "$oom" "$(( $(date +%s) - t0 ))" >> "$out"
  if [ "$oom" = 1 ] || [ "$mb" -gt $(( CAP * 80 / 100 )) ]; then
    f="$S/ESCALATE-capacity-$name-$day"
    [ -e "$f" ] || [ -e "$f.handled" ] || printf 'capacity %s on main %s: peak %s MB of %s MB cap (oom=%s rc=%s)\n' "$name" "${sha:0:8}" "$mb" "$CAP" "$oom" "$rc" > "$f"
  fi
done
rm -f /tmp/cap-$$.out /tmp/cap-$$.err
exit 0
