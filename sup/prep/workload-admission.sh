exec 9> "${BALOOT_LOCK_ROOT:-$D}/.prep-$SLOT.lock"
flock -n 9 || exit 0
INITIAL_PENDING=$(task_lease initial-pending "$SLOT") || exit 1
[ -e "$S/STOP" ] && exit 0
paused=$(GH_NOCACHE=1 gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length 2>/dev/null) || {
  log "INFRA: pause state unreadable; no new claims"; printf '%s\n' "$(date -u +%FT%TZ) pause state unreadable" > "$S/prep-pause-unknown-$SLOT"; exit 0;
}
[[ "$paused" =~ ^[0-9]+$ ]] || { log "INFRA: invalid pause observation; no new claims"; exit 0; }
[ "$paused" != 0 ] && { log "owner pause active; no new claims"; exit 0; }

# claim.sh owns the atomic cross-host reservation. Do not serialize network
# discovery, logs or state transfers behind a second host-wide selection lock.
merged=$(cat "$S/merged" 2>/dev/null || echo 0)
inflight=$(gh pr list -R "$R" --state open --limit 200 --label autopilot --json number --jq length)
# The goal caps NEW work only (adopting or starting PRs); PRs already in flight are always fixed.
cap=0; [ $(( merged + inflight )) -ge "$GOAL" ] && cap=1
# Watchdog: a PR labelled preparing is healed only by watchdog.py R12, under the central claim mutex.
# Prep never removes a working marker or label based on an earlier liveness observation.
# Baloot port (one pilot, two hosts): an atomic cross-host PR claim. Every slot on either host claims a PR by mkdir of
# claimlock-<pr> in the khalidWorks state dir (sknana reaches it over the existing link key), so two hosts never work one PR.
export KW_SSH="timeout 60 ssh -i /home/khalid/.ssh/id_ed25519_khalidworks -p 2222 -o BatchMode=yes -o ConnectTimeout=10 khalid@192.168.100.100"
KW_S=/home/khalid/work/baloot-autopilot3/baloot-state
# Supervisor 2026-11-08 (lesson 35): clean-runs.sh was only started by baloot.sh (merge slot, khalidWorks only), so sknana never
# cleaned and kept 183 finished run dirs (clone + node_modules each) on its HDD. Prep slots on any host other than khalidWorks start it
# with the same 30-min stamp; clean-runs.sh itself skips every run dir a process uses or that changed in the last 120 minutes.
if [ "${BALOOT_HOST:-khalidWorks}" != khalidWorks ] && [ -z "$(find "$S/.last-clean" -mmin -30 2>/dev/null)" ]; then
  touch "$S/.last-clean"; systemd-run --user --collect --unit="baloot-clean-runs-$(date +%s)" /usr/bin/python3 -B "$D/sup/run-landed.py" clean-runs.sh > /dev/null 2>&1 || true
fi
# Supervisor 2026-11-08 (lesson 44): five pushes failed today on a network blip ("Could not resolve host", sknana DNS) and each
# threw away a whole round (hours of agent work). gpush retries ONLY network/transport errors with backoff (15,30,60,120,240 s);
# hook rejections, non-fast-forward and lease failures return at once with the same output, so their existing handling is unchanged.
