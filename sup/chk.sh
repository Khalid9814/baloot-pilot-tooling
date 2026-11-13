# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
cd /home/khalid/work/baloot-autopilot3
date -u +%FT%TZ; bash deferred-release.sh 2>&1 | tail -4; ls baloot-state/ESCALATE-[0-9]* 2>/dev/null; cat baloot-state/current; ls baloot-state/priority-queue | tr '\n' ' '; echo
grep -acE 'PR #[0-9]+ merged \(' baloot-log.txt; grep -aE 'merged \(|prep[0-9]\] (opened|PR|taking)|sent back' baloot-log.txt | tail -8 | cut -c1-140
gh -R Khalid9814/baloot-platform pr list --state open --limit 40 --json number,headRefOid,labels -q '.[]|"#\(.number) \(.headRefOid[0:8]) [\([.labels[].name|sub("autopilot:";"")]|join(","))]"' | tr '\n' ' '
uptime
Q=/home/khalid/work/baloot-autopilot3/baloot-state/priority-queue; n=0; for f in "$Q"/*.md; do [ -e "$f" ] || continue; grep -q '^GATE-A1-DONE:' "$f" && continue; ok=1; for g in $(grep -m1 '^GATE-MERGED:' "$f" | cut -d: -f2); do [ "$(cd /home/khalid/work/baloot-platform && gh pr view "$g" --json state --jq .state 2>/dev/null)" = MERGED ] || ok=0; done; [ $ok = 1 ] && n=$((n+1)); done; echo "QUEUE ready=$n$( [ $n -lt 3 ] && echo '  <<< LOW: add items')"
