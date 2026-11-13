#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Audit: autopilot merges without the manual pre-merge CodeQL dispatch (SUPERVISOR_RULES section 4 item 4).
R=Khalid9814/baloot-platform
out=/home/khalid/work/baloot-autopilot3/codeql-audit.md
{
echo "| PR | merged (UTC) | head sha | pre-merge CodeQL dispatch on head | CodeQL on main after merge (push run) |"
echo "|---|---|---|---|---|"
for pr in 1526 1534 1527 1532 1528 1533 1536 1535 1508 1525 1529 1530 1537 1539 1531 1541; do
  j=$(gh pr view $pr -R $R --json mergedAt,headRefOid,mergeCommit)
  at=$(echo "$j" | jq -r .mergedAt); head=$(echo "$j" | jq -r .headRefOid); mc=$(echo "$j" | jq -r .mergeCommit.oid)
  pre=$(gh api "repos/$R/actions/runs?head_sha=$head&event=workflow_dispatch&per_page=20" --jq '[.workflow_runs[] | select(.name=="Security Scans")] | length')
  run=$(gh api "repos/$R/actions/runs?head_sha=$mc&event=push&per_page=20" --jq '[.workflow_runs[] | select(.name=="Security Scans")] | first | if .==null then "" else "\(.id)" end')
  if [ -n "$run" ]; then
    cq=$(gh api "repos/$R/actions/runs/$run/jobs" --jq '[.jobs[] | select(.name=="CodeQL")] | first | "\(.conclusion // .status)"')
    post="$cq ([run](https://github.com/$R/actions/runs/$run))"
  else post="no push run found"; fi
  [ "$pre" -gt 0 ] && prev="yes ($pre)" || prev="**no**"
  echo "| #$pr | $at | ${head:0:8} | $prev | $post |"
done
} > "$out"
cat "$out"
