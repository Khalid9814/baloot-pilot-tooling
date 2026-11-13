#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Daily Baloot autopilot KPIs (adapted from Aqar sup/kpi.sh, owner transfer doc 2026-11-09). Riyadh day (UTC+3), both hosts' logs.
# Usage: kpi.sh [YYYY-MM-DD]
set -u
D=/home/khalid/work/baloot-autopilot3; LOG=$D/baloot-log.txt; SK=$D/baloot-state/sknana-log.txt
day="${1:-$(TZ=Asia/Riyadh date +%F)}"
from=$(date -u -d "$day 00:00 +0300" +%FT%T); to=$(date -u -d "$day 00:00 +0300 + 1 day" +%FT%T)
L=$(cat "$LOG" "$SK" 2>/dev/null | awk -v a="$from" -v b="$to" '$1>=a && $1<b')
c() { printf '%s\n' "$L" | grep -cE "$1"; }
merged=$(printf '%s\n' "$L" | grep -oE 'PR #[0-9]+ merged \(' | grep -oE '[0-9]+' | sort -u)
nm=$(printf '%s\n' "$merged" | grep -c .)
echo "# Baloot autopilot KPIs - Riyadh day $day"
echo "merges: $nm $(echo $merged)"
tot=0; zero=0
for p in $merged; do r=$(cat "$LOG" "$SK" | grep -c "fixing PR #$p "); tot=$((tot + r)); [ "$r" -eq 0 ] && zero=$((zero + 1)); done
[ "$nm" -gt 0 ] && echo "avg fix rounds per merged PR (lifetime): $(echo "scale=1; $tot/$nm" | bc)" && echo "first-pass merges (0 fix rounds): $zero/$nm"
echo "fix rounds started: $(c 'fixing PR #')"
echo "local gate: passed $(c 'local CI gate passed') | failed $(c 'local CI gate failed|still failing') | infra-only/timeout $(c 'hit only infrastructure failures') | light (CI exception) $(c 'light gate passed')"
echo "gate speed: area skips $(c 'SPEED: area skip') | cached steps $(c 'SPEED: cached PASS')"
echo "pre-review: approve $(c 'pre-review approved') | blocked $(c 'pre-review blocked')"
echo "cloud review: PASS $(c 'AUTOREVIEW #[0-9]+ [0-9a-f]+ PASS') | CHANGES $(c 'AUTOREVIEW #[0-9]+ [0-9a-f]+ CHANGES')"
echo "sent back: checks $(c 'sent back for fixing \(checks\)') | conflicts $(c 'sent back for fixing \(conflicts\)') | review $(c 'sent back for fixing \(review\)')"
echo "real conflicts resolved by Codex: $(c 'conflicts with main resolved by Codex') | not resolved $(c 'Codex could not resolve')"
echo "escalations: $(c 'escalated to supervisor|ESCALATED|escalated \(') | repeat-finding stops $(c 'same review finding blocked')"
echo "CI mismatches (local passed, CI failed): $(c 'ci-feedback: CI mismatch')"
echo "load pauses: $(c 'paused: 5-min load')"
