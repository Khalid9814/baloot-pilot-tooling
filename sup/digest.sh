#!/bin/bash
source /home/khalid/work/baloot-autopilot3/sup/patch-id.sh
# Supervisor digest: only what changed since the previous run, plus a to-do list (supervisor 2026-10-30, token reduction).
# Auto-skips review of prepared PRs whose net diff equals the last supervisor-reviewed net diff (only main moved).
set -u
A=/home/khalid/work/baloot-autopilot3; S=$A/baloot-state; R=Khalid9814/baloot-platform; REPO=/home/khalid/work/baloot-platform
D=$S/sup-digest; mkdir -p "$D"; REV=$S/sup-reviewed; touch "$REV"
echo "$(TZ=Asia/Riyadh date '+RIYADH %A %Y-%m-%d %H:%M') | $(date -u +%H:%MZ) | load $(cut -d' ' -f1 /proc/loadavg)"
cd "$A" && bash deferred-release.sh > /dev/null 2>&1
merged=$(grep -acE 'PR #[0-9]+ merged \(' $A/baloot-log.txt); slot=$(awk '{print $1}' $S/current 2>/dev/null)
# new important log lines since last run
size=$(stat -c %s $A/baloot-log.txt); off=$(cat $D/log-offset 2>/dev/null || echo "$size"); [ "$off" -gt "$size" ] && off=0
events=$(tail -c +$((off+1)) $A/baloot-log.txt | grep -aE 'merged \(|sent back|escalated|NO_TASK|opened draft|BLOCKED|takes the merge slot|stopped|paused|failed|ERROR|conflicts|merge held|LOW' | grep -av 'early CodeQL' | cut -c12-20,21-170 | tail -20)
echo "$size" > $D/log-offset
# PR table
cd "$REPO"
gh -R "$R" pr list --state open --limit 50 --json number,headRefOid,labels,title \
  -q '.[]|"\(.number) \(.headRefOid) \([.labels[].name|sub("autopilot:";"")]|join(",")) \(.title[0:60])"' > $D/prs.new 2>/dev/null || { echo "gh pr list failed"; exit 1; }
changed=$(diff <(cut -d' ' -f1-3 $D/prs.old 2>/dev/null) <(cut -d' ' -f1-3 $D/prs.new) | grep -E '^[<>]' | awk '{print $2}' | sort -un | tr '\n' ' ')
todo=""
while read -r n h l t; do
  case ",$l," in *,prepared,*|*,ready,*) ;; *) [ "$n" = "$slot" ] || continue ;; esac
  rh=$(awk -v p="$n" '$1==p{print $2}' "$REV"); [ "$rh" = "$h" ] && continue
  rp=$(awk -v p="$n" '$1==p{print $3}' "$REV")
  if [ -n "$rp" ]; then
    git fetch -q origin main "pull/$n/head:refs/sup/pr$n" 2>/dev/null
    mb=$(git merge-base origin/main "$h" 2>/dev/null)
    pid=$(pilot_patch_id "$mb" "$h" -- . ':!.autopilot' ':!docs/code-map' ':!contracts/package_file_manifest.json' ':!README.md' ':!docs/architecture/module-inventory.json' ':!app/__tests__/fixtures/theme-paint-inventory.json' ':!admin-web/src/tests/fixtures/theme-paint-inventory.json' ':!test/fixtures/feedback-role-inventory.json') || pid=
    if [ -n "$pid" ] && [ "$pid" = "$rp" ]; then
      grep -v "^$n " "$REV" > "$REV.tmp"; echo "$n $h $pid" >> "$REV.tmp"; mv "$REV.tmp" "$REV"
      echo "AUTO-OK #$n ${h:0:8}: same net diff as reviewed head (only main moved)"; continue
    fi
  fi
  todo+="  REVIEW #$n ${h:0:8} [$l] $t  -> sup/review.sh $n"$'\n'
done < $D/prs.new
for e in $(ls $S | grep -E '^ESCALATE-nightly-security-'); do todo+="  NIGHTLY SECURITY RED $e -> merges are held: read the run, fix root cause (queue 00 item), re-run, then rm"$'\n'; done
for e in $(ls $S | grep -E '^ESCALATE-notask-'); do todo+="  NOTASK-ESCALATION $e -> read it, fix the reason or re-gate it in priority-queue, then rm"$'\n'; done
for e in $(ls $S | grep -E '^ESCALATE-[0-9]+$'); do todo+="  ESCALATION ${e#ESCALATE-} -> sup/why.sh ${e#ESCALATE-}"$'\n'; done
for n in $(echo "$events" | grep -oE 'PR #[0-9]+ sent back for fixing \(checks\)' | grep -oE '[0-9]+' | sort -u); do
  todo+="  CI FAIL #$n -> sup/why.sh $n (root-cause + guidance)"$'\n'; done
for n in $(echo "$events" | grep -oE 'PR #[0-9]+ merged \(' | grep -oE '[0-9]+' | sort -u); do
  grep -q "^MERGED $n\$" $D/merged-seen 2>/dev/null || { echo "MERGED $n" >> $D/merged-seen; todo+="  MERGED #$n -> queue follow-ups if any (listing/checkout series)"$'\n'; }; done
# NO_TASK reasons from live prep runs (first line only)
for f in $A/baloot-runs/prep*/repo/.autopilot/NO_TASK.md; do [ -f "$f" ] || continue; [ "$f" -nt $D/prs.old ] 2>/dev/null || continue
  todo+="  NO_TASK $(basename $(dirname $(dirname $(dirname $f)))): $(grep -m1 -v '^#' "$f" | cut -c1-120)"$'\n'; done
# queue readiness (cheap: cached per queue listing)
Q=$S/priority-queue; qk=$(ls $Q | md5sum | cut -c1-12)
if [ "$(cat $D/queue-key 2>/dev/null)" != "$qk" ] || [ -n "$(echo "$events" | grep 'merged (')" ]; then
  n=0; for f in "$Q"/*.md; do [ -e "$f" ] || continue; grep -q '^GATE-A1-DONE:' "$f" && continue; ok=1
    for g in $(grep -m1 '^GATE-MERGED:' "$f" | cut -d: -f2); do [ "$(gh pr view "$g" -R $R --json state --jq .state 2>/dev/null)" = MERGED ] || ok=0; done
    [ $ok = 1 ] && n=$((n+1)); done; echo "$n" > $D/queue-ready; echo "$qk" > $D/queue-key
fi
qr=$(cat $D/queue-ready 2>/dev/null || echo '?'); [ "$qr" != '?' ] && [ "$qr" -lt 3 ] && todo+="  QUEUE LOW ($qr ready) -> add items"$'\n'
alerts=$(cat $S/ALERTS.open 2>/dev/null)
[ -n "$alerts" ] && todo+="  ALERTS open (see list) -> diagnose the ROOT CAUSE; PushNotification the owner for any CRIT or a WARN not seen at the previous check"$'\n'
# Supervisor 2026-11-04: #1881/#1882 sat ~5h with only the 'autopilot' label (prepared lost after an escalation resolve) and never re-entered the merge loop.
while read -r n h l t; do [ "$l" = "autopilot" ] && [ "$n" != "$slot" ] && todo+="  ORPHAN #$n ${h:0:8}: no state label (prepared/needs-fix/hold) -> reviewed? add autopilot:prepared, else needs-fix"$'\n'; done < $D/prs.new
mv $D/prs.new $D/prs.old
echo "merges $merged | slot ${slot:-none} | open $(wc -l < $D/prs.old) | queue ready $qr | changed PRs: ${changed:-none}"
[ -n "$alerts" ] && { echo "ALERTS (watchdog):"; echo "$alerts" | sed "s/^/  /"; }
[ -n "$events" ] && { echo "EVENTS:"; echo "$events" | sed 's/^/  /'; }
# Supervisor 2026-11-02: a merge-slot ESCALATE (e.g. "N env <dir>") froze the merge lane for 45 min without showing up here; and a long gap with no merge must be visible.
if [ -e "$S/ESCALATE" ]; then todo+="  MERGE-SLOT ESCALATION ($(( ($(date +%s) - $(stat -c %Y "$S/ESCALATE")) / 60 )) min old): $(head -c 160 "$S/ESCALATE") -> read the run dir, fix the root cause, rm the file"$'\n'; fi
lastm=$(grep -a ' merged (' "$S/../baloot-log.txt" 2>/dev/null | tail -1 | cut -d' ' -f1)
if [ -n "$lastm" ]; then ago=$(( ($(date +%s) - $(date -d "$lastm" +%s)) / 60 )); [ "$ago" -ge 90 ] && todo+="  NO MERGE FOR ${ago} MIN (last $lastm) -> find why: merge slot state, CI, load, ESCALATE"$'\n'; fi
# Owner request 2026-11-06: claimed work that never reached a PR (sup/lost-work.py -> baloot-state/unpushed-work.md). Only claims newer
# than baloot-state/lost-ack alert; after re-queueing them the supervisor writes the current UTC time into lost-ack.
lack=$(cat /home/khalid/work/baloot-autopilot3/baloot-state/lost-ack 2>/dev/null || echo 2026-11-06T00:00:00Z)
while IFS= read -r l; do [ -n "$l" ] && todo+="  $l -> check main/open PRs, re-queue, tell the owner; then date -u +%Y-%m-%dT%H:%M:%SZ > baloot-state/lost-ack"$'\n'; done < <(timeout 60 python3 /home/khalid/work/baloot-autopilot3/sup/lost-work.py "${lack%:*}" 2>/dev/null | grep '^LOST' | cut -c1-170)
if [ -n "$todo" ]; then echo "TODO:"; printf '%s' "$todo"; else echo "NO ACTION NEEDED"; fi
