#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor 2026-11-08 (lesson 36, owner «السبب لازم يتعالج علشان ما يتكرر»): #1685 waited 566 min because needs-fix PRs were
# ordered by number only, so PRs that keep cycling back (1647, 1659, 1665) always took the free seat first.
# Fair order: autopilot:first PRs first (owner 2026-11-04), then inside each group the PR whose last claim is OLDEST
# (never claimed = 0) goes first; ties by PR number. Last-claim stamps are written centrally by sup/claim.sh on khalidWorks
# (every host claims there) and synced to sknana by cmdlink.
# Lesson 52 (#1679 waited 183 min): fairness inside a group is not enough when the first-priority group never empties. AGING: a PR
# whose last claim is older than AGE_MIN minutes (default 180) is promoted ahead of both groups, oldest first. A PR never claimed
# has no stamp; its first sighting is stamped in $S/firstseen-<pr> so its wait is measured from when it entered the queue.
# stdin: lines "<pr> <first:0|1>"   env: S (state dir), AGE_MIN   stdout: PR numbers in fair order, space separated
set -u
S=${S:?S}; AGE=$(( ${AGE_MIN:-180} * 60 )); now=$(date +%s)
while read -r pr first; do
  [[ "$pr" =~ ^[0-9]+$ ]] || continue
  t=$(cat "$S/lastclaim-$pr" 2>/dev/null); [[ "$t" =~ ^[0-9]+$ ]] || t=""
  if [ -z "$t" ]; then
    f=$(cat "$S/firstseen-$pr" 2>/dev/null); [[ "$f" =~ ^[0-9]+$ ]] || { f=$now; echo "$now" > "$S/firstseen-$pr" 2>/dev/null; }
    wait_since=$f; t=0
  else
    wait_since=$t
  fi
  if [ $(( now - wait_since )) -ge "$AGE" ]; then g=0
  elif [ "$first" = 1 ]; then g=1
  else g=2; fi
  echo "$g $wait_since $pr"
done | sort -k1,1n -k2,2n -k3,3n | awk '{printf "%s ", $3}'
