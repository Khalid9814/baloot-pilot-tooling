#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Lightweight supervisor status snapshot (read-only).
# Project constants come from the selected profile (default: baloot-platform).
. "$(dirname "$(readlink -f "$0")")/sup/engine/pilot-profile.sh" && pilot_profile_load || { echo "status: invalid pilot profile" >&2; exit 2; }
S=$PILOT_STATE_DIR; L=$PILOT_LOG_FILE; R=$PILOT_PRODUCT_REPO
if [ -f "$S/merged" ]; then merged_total=$(cat "$S/merged"); else merged_total=n/a; fi
echo "now $(date -u +%FT%H:%MZ) merged_total=$merged_total"
gh pr list -R $R --state merged --limit 8 --json number,mergedAt --jq 'sort_by(.mergedAt)|reverse|.[:3][]|"merged #\(.number) \(.mergedAt)"'
gh pr list -R $R --state open --limit 50 --json number,title,labels --jq '.[]|"#\(.number) \(.title[:42]) [\(.labels|map(.name|sub("autopilot:";""))|join(","))]"'
echo "escalated: $(ls $S | grep ESCALATE | tr '\n' ' ')"
echo "priority-task pending: $(ls $S | grep -c '^priority-task.md$')"
echo "claims: $(ls $S/claims 2>/dev/null | tr '\n' ' ')"
echo "--- slot"; grep -a -E 'PR #' $L | grep -v prep | tail -2 | cut -c1-150
echo "--- prep"; grep -a '\[prep' $L | tail -3 | cut -c1-150
echo "--- pilot"
[ ! -e "$S/STOP" ] || echo "STOP present"
grep -a '\[tooling-pilot\]' "$L" | tail -3 | cut -c1-150
gh issue list -R "$R" --state open --search 'label:pilot:ready,pilot:working,pilot:prepared,pilot:failed' --json number,title,labels --jq '.[]|"#\(.number) \(.title[:42]) [\(.labels|map(.name)|join(","))]"'
journalctl --user --since "-6min" --no-pager 2>/dev/null | grep -c 'syntax error' | sed 's/^/syntax_errors_6min=/'
uptime | sed 's/.*load/load/'
