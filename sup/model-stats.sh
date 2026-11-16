#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Review-model comparison from baloot-log.txt (terra vs sol, since the routing went live). Usage: model-stats.sh [since-iso, default 2026-10-30T12:00]
since=${1:-2026-10-30T12:00}
awk -v since="$since" '
  $1 < since {next}
  /PR #[0-9]+ (pre-review|merge-slot review) model=/ { match($0,/PR #[0-9]+/); pr=substr($0,RSTART+4,RLENGTH-4); match($0,/model=[a-z0-9.-]+/); m=substr($0,RSTART+6,RLENGTH-6); stage=($0 ~ /merge-slot/)?"merge":"pre"; cur[pr]=m; st[pr]=stage; next }
  /PR #[0-9]+ pre-review (APPROVE posted|blocked|could not run)/ { match($0,/PR #[0-9]+/); pr=substr($0,RSTART+4,RLENGTH-4); if (pr in cur) { k=cur[pr]; if ($0 ~ /APPROVE/) a[k]++; else if ($0 ~ /blocked/) b[k]++; else e[k]++; delete cur[pr] } next }
  /gave no verdict; repeating/ { match($0,/PR #[0-9]+/); pr=substr($0,RSTART+4,RLENGTH-4); fb[cur[pr]]++ }
  END { printf "%-14s %8s %8s %8s %10s\n","model","APPROVE","BLOCK","no-run","fallbacks"; for (k in a) seen[k]=1; for (k in b) seen[k]=1; for (k in e) seen[k]=1; for (k in fb) seen[k]=1; for (k in seen) printf "%-14s %8d %8d %8d %10d\n",k,a[k],b[k],e[k],fb[k] }
' /home/khalid/work/baloot-autopilot3/baloot-log.txt
echo "(repair accounting: see baloot-state/pr-lifecycle-N.json; fixcount-N is a compatibility projection; CI failures: grep 'sent back for fixing (checks)' baloot-log.txt)"
