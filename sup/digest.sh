#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor digest: only what changed since the previous run, plus a to-do list (supervisor 2026-10-30, token reduction).
# Review status comes only from the authoritative exact-head evidence check.
set -uo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
# One collection deadline covers external reads and descendants, including lock
# acquisition. Only the child can acknowledge a completely delivered report.
if [ "${1:-}" != --collect ]; then
  budget=${DIGEST_TIMEOUT:-100}
  [[ "$budget" =~ ^[1-9][0-9]*$ ]] && [ "$budget" -le 110 ] || { echo 'invalid digest deadline' >&2; exit 2; }
  timeout --kill-after=2 "$budget" bash "$A/sup/digest.sh" --collect
  rc=$?
  [ "$rc" = 0 ] || echo "digest collection failed (rc=$rc); inspect collection/lock diagnostics; pending events retained" >&2
  exit "$rc"
fi
S=${DIGEST_STATE:-$A/baloot-state}; R=Khalid9814/baloot-platform; REPO=${DIGEST_REPO:-/home/khalid/work/baloot-platform}
LOG=${DIGEST_LOG:-$A/baloot-log.txt}
D=$S/sup-digest; mkdir -p "$D" || exit 1
# Serialize cursor/table updates and buffer a complete report before acknowledging.
exec 9>"$D/digest.lock"
flock -x -w "${DIGEST_LOCK_TIMEOUT:-2}" 9 || { echo 'digest lock busy or unavailable; retry collection' >&2; exit 1; }
report=$(mktemp "$D/report.XXXXXX") || exit 1
trap 'rm -f -- "$report"' EXIT
exec 3>&1 1>"$report"
echo "$(TZ=Asia/Riyadh date '+RIYADH %A %Y-%m-%d %H:%M') | $(date -u +%H:%MZ) | load $(cut -d' ' -f1 /proc/loadavg)" || exit 1
# Queue release is an explicit operation (deferred-release.sh / sup/chk.sh).
merged=$(grep -acE 'PR #[0-9]+ merged \(' "$LOG"); slot=$(awk '{print $1}' $S/current 2>/dev/null)
[[ -z "$slot" || "$slot" =~ ^[1-9][0-9]*$ ]] || { echo 'invalid current slot observation' >&2; exit 1; }
# new important log lines since last run
size=$(stat -c %s "$LOG") || exit 1
off=$(cat "$D/log-offset" 2>/dev/null || echo "$size")
[[ "$off" =~ ^[0-9]+$ ]] || { echo 'invalid digest cursor' >&2; exit 1; }
[ "$off" -gt "$size" ] && off=0
# A concurrent append may end mid-record; retain that suffix for the next run.
captured=$(python3 - "$LOG" "$off" "$size" <<'PYLOG'
import sys
path,offset,limit=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
with open(path,'rb') as f:
    f.seek(offset);raw=f.read(limit-offset)
end=raw.rfind(b'\n')+1
sys.stdout.buffer.write(str(offset+end).encode()+b'\n'+raw[:end])
PYLOG
) || exit 1
size=${captured%%$'\n'*}; pending=""
[[ "$captured" == *$'\n'* ]] && pending=${captured#*$'\n'}
events=$(printf '%s\n' "$pending" | grep -aE 'merged \(|sent back|escalated|NO_TASK|opened draft|BLOCKED|takes the merge slot|stopped|paused|failed|ERROR|conflicts|merge held|LOW|ordering unreadable' | grep -av 'early CodeQL' | cut -c12-20,21-170)
# PR table
cd "$REPO" || exit 1
gh -R "$R" pr list --state open --limit 10000 --json number,headRefOid,labels,title \
  -q '.[]|"\(.number) \(.headRefOid) \([.labels[].name|sub("autopilot:";"")]|join(",")) \(.title[0:60])"' > $D/prs.new 2>/dev/null || { echo "gh pr list failed"; exit 1; }
# gh paginates up to its requested bound. Hitting the bound is incomplete,
# never an apparently complete table. Independently refresh the current slot.
[ "$(wc -l < "$D/prs.new")" -lt 10000 ] || { echo 'open PR inventory exceeded collection bound' >&2; exit 1; }
if [ -n "$slot" ]; then
  slot_row=$(gh pr view "$slot" -R "$R" --json number,state,headRefOid,labels,title \
    --jq 'select(.state=="OPEN")|"\(.number) \(.headRefOid) \([.labels[].name|sub("autopilot:";"")]|join(",")) \(.title[0:60])"') || { echo 'current slot observation unavailable' >&2; exit 1; }
  read -r slot_n slot_h slot_labels slot_title <<< "$slot_row"
  [[ "$slot_n" = "$slot" && "$slot_h" =~ ^[0-9a-f]{40}$ && "$slot_row" != *$'\n'* ]] || { echo 'current slot missing, closed or malformed' >&2; exit 1; }
  awk -v n="$slot" '$1!=n' "$D/prs.new" > "$D/prs.new.tmp" && mv "$D/prs.new.tmp" "$D/prs.new" || exit 1
  printf '%s\n' "$slot_row" >> "$D/prs.new" || exit 1
fi
changed=$(diff <(cut -d' ' -f1-3 $D/prs.old 2>/dev/null) <(cut -d' ' -f1-3 $D/prs.new) | grep -E '^[<>]' | awk '{print $2}' | sort -un | tr '\n' ' ')
todo=""
while read -r n h l t; do
  case ",$l," in *,prepared,*|*,ready,*) ;; *) [ "$n" = "$slot" ] || continue ;; esac
  python3 "$A/sup/review-evidence.py" --state "$S" --pr "$n" --head "$h" > /dev/null 2>&1 && continue
  todo+="  REVIEW #$n ${h:0:8} [$l] $t  -> sup/review.sh $n"$'\n'
done < $D/prs.new
for e in $(ls $S | grep -E '^ESCALATE-nightly-security-'); do todo+="  NIGHTLY SECURITY RED $e -> merges are held: read the run, fix root cause (queue 00 item), re-run, then rm"$'\n'; done
for e in $(ls $S | grep -E '^ESCALATE-notask-'); do todo+="  NOTASK-ESCALATION $e -> read it, fix the reason or re-gate it in priority-queue, then rm"$'\n'; done
for e in $(ls $S | grep -E '^ESCALATE-[0-9]+$'); do todo+="  ESCALATION ${e#ESCALATE-} -> sup/why.sh ${e#ESCALATE-}"$'\n'; done
for n in $(echo "$events" | grep -oE 'PR #[0-9]+ sent back for fixing \(checks\)' | grep -oE '[0-9]+' | sort -u); do
  todo+="  CI FAIL #$n -> sup/why.sh $n (root-cause + guidance)"$'\n'; done
for n in $(echo "$events" | grep -oE 'PR #[0-9]+ merged \(' | grep -oE '[0-9]+' | sort -u); do
  todo+="  MERGED #$n -> queue follow-ups if any (listing/checkout series)"$'\n'; done
# NO_TASK reasons from live prep runs (first line only)
for f in $A/baloot-runs/prep*/repo/.autopilot/NO_TASK.md; do [ -f "$f" ] || continue; [ "$f" -nt $D/prs.old ] 2>/dev/null || continue
  todo+="  NO_TASK $(basename $(dirname $(dirname $(dirname $f)))): $(grep -m1 -v '^#' "$f" | cut -c1-120)"$'\n'; done
# Complete fresh read-only admission: packet/dependency contents can change
# without a directory listing change. Reporting never invokes queue-gate writers.
n=0
for f in "$S/priority-queue"/*.md "$S/dedicated-queue"/*.md; do
  [ -f "$f" ] || continue
  family=""
  case "$f" in "$S/dedicated-queue/"*)
    code=$(sed -n 's/^TASK_CODE: *//p' "$f" | sed -n '1p')
    for prefix in $(cat "$S"/dedicated-slot-* 2>/dev/null); do case "$code" in "$prefix"*) family=$prefix;; esac; done;;
  esac
  python3 "$A/sup/queue_readiness.py" "$f" "$S" --family "$family" > "$D/queue-observation.json"; qrc=$?
  case "$qrc" in 0) n=$((n+1));; 1) ;; *) echo "queue readiness observation unavailable: $f" >&2; exit 1;; esac
done
printf '%s\n' "$n" > "$D/queue-ready"

qr=$(cat $D/queue-ready 2>/dev/null || echo '?'); [ "$qr" != '?' ] && [ "$qr" -lt 3 ] && todo+="  QUEUE LOW ($qr ready) -> add items"$'\n'
# Evaluate durable test/blocker receipts even if the watchdog observer is down.
lifecycle=$(python3 -B - "$A/sup" "$S" <<'PYHEALTH'
import sys,time
sys.path.insert(0,sys.argv[1])
from health_invariants import selftest_alerts,blocker_alerts
for key,(severity,message) in {**selftest_alerts(sys.argv[2],time.time()),**blocker_alerts(sys.argv[2],time.time())}.items():
    print(f'{severity} {key}: {message}')
PYHEALTH
) || { echo 'lifecycle health unavailable' >&2; exit 1; }
alerts=$(printf '%s\n%s\n' "$(cat "$S/ALERTS.open" 2>/dev/null)" "$lifecycle" | sed '/^$/d')
[ -n "$alerts" ] && todo+="  ALERTS open (see list) -> diagnose the ROOT CAUSE; PushNotification the owner for any CRIT or a WARN not seen at the previous check"$'\n'
# Supervisor 2026-11-04: #1881/#1882 sat ~5h with only the 'autopilot' label (prepared lost after an escalation resolve) and never re-entered the merge loop.
while read -r n h l t; do [ "$l" = "autopilot" ] && [ "$n" != "$slot" ] && todo+="  ORPHAN #$n ${h:0:8}: no state label (prepared/needs-fix/hold) -> reviewed? add autopilot:prepared, else needs-fix"$'\n'; done < $D/prs.new
echo "merges $merged | slot ${slot:-none} | open $(wc -l < $D/prs.new) | queue ready $qr | changed PRs: ${changed:-none}" || exit 1
[ -n "$alerts" ] && { echo "ALERTS (watchdog):" && echo "$alerts" | sed "s/^/  /" || exit 1; }
[ -n "$events" ] && { echo "EVENTS:" && echo "$events" | sed 's/^/  /' || exit 1; }
# Supervisor 2026-11-02: a merge-slot ESCALATE (e.g. "N env <dir>") froze the merge lane for 45 min without showing up here; and a long gap with no merge must be visible.
if [ -e "$S/ESCALATE" ]; then todo+="  MERGE-SLOT ESCALATION ($(( ($(date +%s) - $(stat -c %Y "$S/ESCALATE")) / 60 )) min old): $(head -c 160 "$S/ESCALATE") -> read the run dir, fix the root cause, rm the file"$'\n'; fi
lastm=$(grep -a ' merged (' "$LOG" 2>/dev/null | tail -1 | cut -d' ' -f1)
if [ -n "$lastm" ]; then ago=$(( ($(date +%s) - $(date -d "$lastm" +%s)) / 60 )); [ "$ago" -ge 90 ] && todo+="  NO MERGE FOR ${ago} MIN (last $lastm) -> find why: merge slot state, CI, load, ESCALATE"$'\n'; fi
# Owner request 2026-11-06: claimed work that never reached a PR (sup/lost-work.py -> baloot-state/unpushed-work.md). Only claims newer
# than baloot-state/lost-ack alert; after re-queueing them the supervisor writes the current UTC time into lost-ack.
lack=$(cat "$S/lost-ack" 2>/dev/null || echo 2026-11-06T00:00:00Z)
lost=$(timeout 60 python3 "$A/sup/lost-work.py" "$lack" --state "$S" --log "$LOG" 2>&1); lost_rc=$?
if [ "$lost_rc" != 0 ]; then
  printf 'lost-work observation unavailable (rc=%s): %s\n' "$lost_rc" "$lost" >&2; exit 1
fi
while IFS= read -r l; do [ -n "$l" ] && todo+="  $l -> check main/open PRs, re-queue, tell the owner; then date -u +%Y-%m-%dT%H:%M:%SZ > baloot-state/lost-ack"$'\n'; done < <(printf '%s\n' "$lost" | grep '^LOST' | cut -c1-170)
if [ -n "$todo" ]; then echo "TODO:" && printf '%s' "$todo" || exit 1; else echo "NO ACTION NEEDED" || exit 1; fi
# No cursor or follow-up acknowledgement is installed until the entire report
# has reached the caller. Appends beyond the captured byte size remain pending.
cat "$report" >&3 || exit 1
mv -- "$D/prs.new" "$D/prs.old" || exit 1
printf '%s\n' "$size" > "$D/log-offset.tmp" && mv -- "$D/log-offset.tmp" "$D/log-offset" || exit 1
