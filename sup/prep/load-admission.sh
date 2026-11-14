# Owner 2026-10-30 (approved): run fewer prep slots when the machine is overloaded (load reached 34 on 16 cores; the device
# stopped answering). Only NEW runs are skipped; a running slot finishes its work. Thresholds use the 5-minute load average.
load5=$(cut -d' ' -f2 /proc/loadavg); cores=$(nproc)
allowed=$(awk -v l="$load5" -v c="$cores" 'BEGIN { if (l < 1.25*c) print 6; else if (l < 1.75*c) print 4; else print 2 }')
# Supervisor 2026-10-30 (owner: link all agents so they ease off together): the shared load governor (governor.py, every minute: kernel
# pressure + load) decides the allowed slots and the vitest worker cap; the old load5 rule above stays as the fallback if the file is stale.
read -r gov_level allowed gov_workers < <(python3 "$D/sup/governor_snapshot.py" "$S/load-level")
allowed=${allowed:-2}
export VITEST_MAX_WORKERS=${gov_workers:-2}

# Supervisor 2026-10-30 (root fix): the queue slot (BALOOT_QUEUE_SLOT, default 6) is the ONLY slot that opens new work from the
# priority queue (owner 2026-10-28), so it is never paused; under load the highest-numbered FIX slots pause instead
# (allowed 4 -> fix slots 1-3 + queue slot; allowed 2 -> fix slot 1 + queue slot).
qslot=${BALOOT_QUEUE_SLOT:-6}
# Lesson 101 (owner 2026-11-09 «مقعد خاص ل1688»): baloot-state/dedicated-slot-<N> holds a TASK_CODE prefix. That slot (khalidWorks only)
# works ONLY on PRs whose title carries "(<prefix>..." and on items of baloot-state/dedicated-queue/; every other slot skips them.
DED=""; [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] && [ -s "$S/dedicated-slot-$SLOT" ] && DED=$(head -1 "$S/dedicated-slot-$SLOT" | tr -cd 'A-Za-z0-9._-')
DEDALL=$(cat "$S"/dedicated-slot-* 2>/dev/null | tr -cd 'A-Za-z0-9._\n-' | sort -u)
DED_PRIO=""
if [ -z "$DED" ] && [ "$SLOT" != "$qslot" ] && [ "$SLOT" -gt $(( allowed - 1 )) ]; then
  [ -e "$S/load-paused-$SLOT" ] || { touch "$S/load-paused-$SLOT"; log "paused: 5-min load $load5 on $cores cores allows $allowed slots"; }
  exit 0
fi
[ -e "$S/load-paused-$SLOT" ] && { rm -f "$S/load-paused-$SLOT"; log "resumed: 5-min load $load5 on $cores cores"; }
