#!/bin/bash
# Owner 2026-11-09 «اللي ماله فايده يحذف»: remove stale Baloot test temp dirs from /tmp (older than 2h so no running check is touched).
# Aqar (aqar-*) and browser (.org.chromium.*) entries are not touched.
LOG=/home/khalid/work/baloot-autopilot3/baloot-state/tmp-clean.log
echo "start $(date -u +%FT%TZ) entries=$(ls -f /tmp | wc -l)" >> $LOG
n=0
for pat in 'authoritative-boundary-*' 'room-connection-boundary-*' 'timer-boundary-*' 'bot-drain-boundary-*' \
           'room-create-resync-boundary-*' 'requirement-test-execution-*' 'requirement-test-report-*' \
           'state-machine-proof-list-*' 'state-machine-proof-static-list-*' 'typecheck-specs-shard-*' 'gate-tmp-*'; do
  c=$(find /tmp -mindepth 1 -maxdepth 1 -user khalid -name "$pat" -mmin +120 -print0 | xargs -0 -r -n 500 rm -rf -- 2>/dev/null; echo done)
  echo "  $pat cleaned" >> $LOG
done
find /dev/shm/baloot-pg -mindepth 1 -maxdepth 1 -mmin +360 -exec rm -rf -- {} + 2>/dev/null
find /dev/shm -mindepth 1 -maxdepth 1 -user khalid -name 'gate-tmp-*' -mmin +120 -exec rm -rf -- {} + 2>/dev/null
echo "end $(date -u +%FT%TZ) entries=$(ls -f /tmp | wc -l)" >> $LOG
