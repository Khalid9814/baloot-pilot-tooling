#!/bin/bash
# Lesson 85 (Aqar transfer item 2): every 3 h run the SAME local gate on a clean origin/main checkout, in the same environment
# (fresh clone with --reference, nm-cache root+api, disposable PostgreSQL 18 with migrations, gate_slot_run.py: private TMPDIR,
# npm prefer-offline), and store each step's exit code in baloot-state/main-baseline.json. gate.py then fails a PR only on a step
# that PASSES on main; a step that also fails on main is reported "PRE-EXISTING on main". The list of steps is exactly gate.py's
# own (one list for both sides). Steps failing on main are listed in main-baseline-failing.txt (target: empty).
set -u
D=/home/khalid/work/baloot-autopilot3; S=$D/baloot-state; R=Khalid9814/baloot-platform; LOG=$D/baloot-log.txt
W=$D/baloot-runs/main-baseline; PGBIN=/usr/lib/postgresql/18/bin; PGD=""
log() { echo "$(date -u +%FT%TZ) [baseline] $*" >> "$LOG"; }
exec 9> "$D/.main-baseline.lock"; flock -n 9 || exit 0
# Lesson 157 (2026-11-10: PR gates waited 4-30 min for the single heavy-check lock while this 60-min baseline gate ran beside them
# and the last baseline timed out): the baseline never competes with a PR gate. If a PR gate holds the heavy lock, defer to the next run.
exec 7> "$D/.gate.lock"; if ! flock -n 7; then echo "$(date -u +%FT%TZ) [baseline] deferred: a PR gate holds the heavy-check lock" >> "$D/baloot-log.txt"; exit 0; fi; exec 7>&-
cleanup() { [ -n "$PGD" ] && "$PGBIN/pg_ctl" -D "$PGD" -m immediate stop > /dev/null 2>&1; [ -L "$W/pgdata" ] && rm -rf "$(readlink -f "$W/pgdata")"; }
trap cleanup EXIT
rm -rf "$W"; mkdir -p "$W"
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate > "$W/clone.log" 2>&1 || { log "clone failed"; exit 1; }
cd "$W/repo" || exit 1
sha=$(git rev-parse HEAD)
bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || { log "npm (root) failed"; exit 1; }
bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || log "apps/api npm failed (continuing)"
port=""; for p in $(seq 56490 56499); do ss -ltn | grep -q "127.0.0.1:$p " || { port=$p; break; }; done
if [ -n "$port" ] && [ -x "$PGBIN/initdb" ]; then
  mkdir -p "/dev/shm/baloot-pg/main-baseline" && ln -sfn /dev/shm/baloot-pg/main-baseline "$W/pgdata"; PGD="$W/pgdata"
  "$PGBIN/initdb" -D "$PGD" -U baloot_ci --auth=trust -E UTF8 --locale=C.UTF-8 > "$W/pg-init.log" 2>&1 && \
  "$PGBIN/pg_ctl" -D "$PGD" -l "$W/pg.log" -w -t 60 -o "-p $port -c listen_addresses=127.0.0.1 -c unix_socket_directories=$PGD -c fsync=off -c synchronous_commit=off -c full_page_writes=off" start > /dev/null 2>&1 && \
  "$PGBIN/createdb" -h 127.0.0.1 -p "$port" -U baloot_ci baloot_tmp_baseline && {
    export DATABASE_URL="postgresql://baloot_ci:baloot_ci@127.0.0.1:$port/baloot_tmp_baseline?schema=public" BALOOT_DISPOSABLE_DATABASE=1 BALOOT_LOCAL_PG_PORT=$port
    npm --prefix apps/api run db:migrate:deploy > "$W/pg-migrate.log" 2>&1 || log "migrate failed (continuing)"; }
fi
export VITEST_MAX_WORKERS=2 BALOOT_GATE_BASELINE_OUT="$W/baseline.json"
nice -n 10 /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 3600 \
  /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$W/repo" --base origin/main > "$W/gate.log" 2>&1
rc=$?
# Lesson 113 (Aqar addendum 15b/16): peak memory of each whole-project Node step under the CI heap ceiling, on this same clean main.
bash "$D/sup/capacity.sh" "$W/repo" "$sha" > "$W/capacity.log" 2>&1 || log "capacity measurement failed (continuing)"
if [ -s "$W/baseline.json" ]; then
  cp "$W/baseline.json" "$S/main-baseline.json.tmp" && mv "$S/main-baseline.json.tmp" "$S/main-baseline.json"
  python3 -c "import json;d=json.load(open('$S/main-baseline.json'));print('\n'.join(k for k,v in d['steps'].items() if v not in (0,None)))" > "$S/main-baseline-failing.txt"
  log "main baseline on ${sha:0:8}: gate rc=$rc, $(grep -c . "$S/main-baseline-failing.txt") step(s) failing on main"
  # Owner 2026-11-11 DAILY-POLISH F2: the EXACT names of the tests failing on this clean main -> main-known-failures.auto.txt (replaced
  # each baseline; read by sup/main-known-only.py beside the manual registry). Exact names only, never broadened.
  _mk=$(/usr/bin/python3 "$D/sup/main-known-auto.py" "$sha" "$S/main-known-failures.auto.txt" "$W/gate.log" "$W"/gate-*-logs/*.log 2>&1) \
    && log "auto main-known registry: $_mk" || log "auto main-known registry NOT written: ${_mk:0:200}"
else
  log "main baseline on ${sha:0:8}: no result (gate rc=$rc); previous baseline kept"
fi
