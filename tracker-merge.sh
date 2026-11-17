#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Owner approval 2026-10-23: after every merge, update that PR's row(s) in the Issue #1476 launch tracker.
# Called by baloot.sh (async) with the merged PR number. Log: tracker.log
# All merged PRs of the same item are passed together, so a sliced item becomes done only when every slice is merged.
pr=$1; D=/home/khalid/work/baloot-autopilot3
S=${BALOOT_STATE:-$D/baloot-state}; LOG=${BALOOT_LOG:-$D/tracker.log}
LOCK_ROOT=${BALOOT_LOCK_ROOT:-$D}; T=$S/tracker/merge-$pr.tsv
mkdir -p "${T%/*}"
exec >> "$LOG" 2>&1
exec 9> "$LOCK_ROOT/.tracker.lock"; flock -w 1800 9 || { echo "lock busy for #$pr"; exit 0; }
echo "$(date -u +%FT%TZ) PR #$pr"
# Baloot port: Aqar’s i1476 evidence collector is historical run-state data absent from the complete package archive.
echo "historical i1476 tracker evidence collector is not bundled; skipping this legacy tracker update"
exit 0
ids=$(awk -F'\t' -v p="$pr" '$1 == p {print $4 "," $5}' "$T.all" | tr ',' '\n' | grep . | sort -u)
[ -n "$ids" ] || { echo "  no tracker id in #$pr title/Item line"; rm -f "$T.all"; exit 0; }
awk -F'\t' -v want="$(echo $ids | tr ' ' ',')" 'BEGIN{n=split(want,w,","); for(i=1;i<=n;i++) W[w[i]]=1}
  NF>=8 { split($4 "," $5, a, ","); for (k in a) if (a[k] in W) { print; break } }' "$T.all" > "$T"
rm -f "$T.all"
echo "  ids: $(echo $ids | tr '\n' ' ') prs: $(cut -f1 "$T" | tr '\n' ' ')"
python3 "$D/tracker.py" apply "$T"
