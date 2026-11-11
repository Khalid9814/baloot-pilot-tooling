#!/bin/bash
# Durable alert delivery has its own service budget. Question collectors and
# self-tests run in independent transient units, never ahead of pending alerts.
A=/home/khalid/work/baloot-autopilot3
if [ "${1:-}" = --deliver ]; then
  # Independent channels: a stalled optional Telegram request cannot delay wake.
  timeout -k 5 25 bash "$0" --telegram "$2" & telegram=$!
  timeout -k 5 25 bash "$0" --wake "$2" & wake=$!
  rc=0; wait "$telegram" || rc=1; wait "$wake" || rc=1
  exit "$rc"
fi
if [ "${1:-}" = --telegram ]; then
  eval "$(sed -n '/^tg()/,/^}/p' "$A/baloot.sh")"
  rc=0
  while IFS= read -r line; do tg "$line" || rc=1; done < "$2"
  exit "$rc"
fi
if [ "${1:-}" = --wake ]; then
  rc=0
  while IFS= read -r line; do
    case "$line" in CRITICAL*)
      bash "$A/sup/wake-supervisor.sh" "crit-$(printf '%s' "$line" | md5sum | cut -c1-12)" "$line" || rc=1 ;;
    esac
  done < "$2"
  exit "$rc"
fi
if [ "${1:-}" = --selftest ]; then
# Owner 2026-11-08: the pilot's regression self-test runs every 6 h; a failure wakes the supervisor (CRIT)
st="$A/baloot-state/selftest.stamp"
if [ -z "$(find "$st" -mmin -360 2>/dev/null)" ]; then
  touch "$st"
  if ! timeout 600 bash "$A/sup/selftest.sh" > "$A/baloot-state/selftest.last" 2>&1; then
    echo "$(date -u +%FT%TZ) [watchdog] CRIT pilot self-test FAILED: $(grep -c '^FAIL' "$A/baloot-state/selftest.last") case(s); see baloot-state/selftest.last" >> "$A/baloot-log.txt"
    bash "$A/sup/wake-supervisor.sh" "selftest-$(date -u +%m%d%H)" "Pilot self-test FAILED: $(grep '^FAIL' "$A/baloot-state/selftest.last" | head -5 | tr '\n' ';')"
  fi
fi
  exit 0
fi
exec 9> "$A/.watchdog.lock"; flock -n 9 || exit 0
pending="$A/baloot-state/watchdog/pending.txt"
out="$A/baloot-state/watchdog/outbox.txt"
deliver_pending() {
  [ -s "$pending" ] || return 0
  if timeout -k 5 60 bash "$0" --deliver "$pending"; then
    rm -f "$pending"
  else
    echo "$(date -u +%FT%TZ) [watchdog] delivery pending; retained for retry" >> "$A/baloot-log.txt"
  fi
}
# Retry durable undelivered messages before a new detector can replace outbox.
deliver_pending
timeout -k 5 60 python3 -B "$A/watchdog.py" || true
if [ -s "$out" ]; then
  # Publish pending before clearing the producer output. A crash may duplicate
  # delivery, but cannot make cooldown timestamps lose undelivered alerts.
  if { [ ! -f "$pending" ] || cat "$pending"; cat "$out"; } | sort -u > "$pending.tmp" &&
     mv "$pending.tmp" "$pending"; then
    : > "$out"
  fi
fi
deliver_pending
submit() {
  local unit=$1 budget=$2; shift 2
  timeout -k 2 5 systemd-run --user --collect --quiet --no-block --unit="baloot-watchdog-$unit" \
    --property=Type=oneshot --property="TimeoutStartSec=$budget" \
    timeout "$budget" "$@" >> "$A/baloot-log.txt" 2>&1 || true
}
submit delivery 45 python3 "$A/sup/request-delivery.py"
submit owner-ask 300 python3 "$A/sup/owner-ask.py"
submit github-ask 300 bash "$A/sup/github-ask.sh"
submit reminders 120 python3 "$A/sup/plan-reminders.py"
submit selftest 650 bash "$A/watchdog.sh" --selftest
exit 0
