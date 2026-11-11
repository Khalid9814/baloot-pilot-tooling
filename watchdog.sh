#!/bin/bash
# Runs watchdog.py, then pushes NEW alerts to Telegram through the same optional channel the autopilot already has (tg in baloot.sh).
# Telegram stays silent unless BALOOT_NOTIFY=1 and ~/.config/baloot-autopilot/telegram.env exists (see telegram.env.example). No secret is read or printed here.
A=/home/khalid/work/baloot-autopilot3
exec 9> "$A/.watchdog.lock"; flock -n 9 || exit 0
python3 -B "$A/watchdog.py" || exit 0
# Owner 2026-11-11 DAILY-POLISH F4: ask (never record) the owner's exact .github approval for a PR that is up to date, green and
# cloud-PASS on its head; once per head; it wakes the supervisor itself. Bounded so the watchdog tick always finishes.
timeout 45 python3 "$A/sup/request-delivery.py" >> "$A/baloot-log.txt" 2>&1 || true
timeout 300 python3 "$A/sup/owner-ask.py" >> "$A/baloot-log.txt" 2>&1 || true
timeout 300 bash "$A/sup/github-ask.sh" >> "$A/baloot-log.txt" 2>&1 || true
timeout 120 python3 "$A/sup/plan-reminders.py" >> "$A/baloot-log.txt" 2>&1 || true
eval "$(sed -n '/^tg()/,/^}/p' "$A/baloot.sh")"
out="$A/baloot-state/watchdog/outbox.txt"
[ -s "$out" ] && while IFS= read -r line; do tg "$line"; done < "$out"
# Owner 2026-11-08: every NEW critical alert also wakes the supervisor session directly
[ -s "$out" ] && grep '^CRITICAL' "$out" | while IFS= read -r line; do
  bash "$A/sup/wake-supervisor.sh" "crit-$(printf '%s' "$line" | md5sum | cut -c1-12)" "$line"
done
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
