# Owner 2026-10-30 (approved «اعتمدها»): disposable PostgreSQL 18 per prep run, so Codex runs DB-backed tests BEFORE pushing
# instead of learning about failures from GitHub CI one round at a time (#1734 took 3 rounds). Own throwaway cluster on
# 127.0.0.1:564<slot>x (never 5432/5433/5434), trust auth, fsync off, data inside the run dir, stopped and removed on exit.
PGBIN=/usr/lib/postgresql/18/bin; PGD=""
# Supervisor 2026-11-08 (owner «سوها انت»): sknana has only system PostgreSQL 16 and no passwordless sudo, so PostgreSQL 18.6
# (same PGDG build as khalidWorks, sha256-verified debs) is extracted in user space under ~/opt/pg18. System PostgreSQL untouched.
if [ ! -x "$PGBIN/initdb" ] && [ -x "$HOME/opt/pg18/usr/lib/postgresql/18/bin/initdb" ]; then
  PGBIN=$HOME/opt/pg18/usr/lib/postgresql/18/bin
  export LD_LIBRARY_PATH="$HOME/opt/pg18/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
PGBIN=$(python3 "$D/sup/host_prerequisites.py" --pgbin)

pg_stop() {
  [ -n "${PGD:-}" ] || return 0
  local actual=$PGD
  [ ! -L "$PGD" ] || actual=$(readlink -f "$PGD") || return 1
  if [ -f "$PGD/postmaster.pid" ]; then
    python3 "$D/sup/preparation_stage.py" "$S" postgres-stop 90 "$PGBIN/pg_ctl" -D "$PGD" -m immediate stop >/dev/null 2>&1 || return 1
  fi
  [ -z "${PG_RESOURCE_FD:-}" ] || resource_release "$PG_RESOURCE_FD"
  PG_RESOURCE_FD=""
  if [ -d "$actual" ]; then python3 "$D/sup/resource_lifetime.py" retire "$actual" || return 1; fi
  [ ! -L "$PGD" ] || rm -- "$PGD"
  PGD=""
}

pg_start() { # run dir -> exports DATABASE_URL on success
  local w=$1 port p
  [ -x "$PGBIN/initdb" ] || return 1
  # A run killed hard (timeout -9) can leave its cluster running: stop every leftover of this slot first.
  # Prior runs retain their own PostgreSQL custody; cleanup never stops another
  # server based on a directory name or its age.

  port=""; for p in $(seq $((56400 + SLOT * 10)) $((56409 + SLOT * 10))); do ss -ltn | grep -q "127.0.0.1:$p " || { port=$p; break; }; done
  [ -n "$port" ] || return 1
  PGD="$w/pgdata"
  mkdir -p "$w/pgsocket" || return 1
  chmod 700 "$w/pgsocket"
  # Lesson 75 item 4: the throwaway test cluster lives in RAM (/dev/shm) when >= 4 GB is free; $w/pgdata is a symlink so every
  # existing path (cleanup loop, unix socket dir) keeps working. Falls back to disk otherwise.
  if [ "$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2{print $4}')" -ge 4194304 ] 2>/dev/null; then
    mkdir -p "/dev/shm/baloot-pg/$(basename "$w")" && ln -sfn "/dev/shm/baloot-pg/$(basename "$w")" "$PGD"
  fi
  mkdir -p "$PGD" || return 1
  resource_lease "$(readlink -f "$PGD")" owner || return 1
  PG_RESOURCE_FD=$RESOURCE_LEASE_LAST_FD
  rm -f "$PGD/.resource-owner.json"
  python3 "$D/sup/preparation_stage.py" "$S" postgres-init 120 "$PGBIN/initdb" -D "$PGD" -U baloot_ci --auth=trust -E UTF8 --locale=C.UTF-8 > "$w/pg-init.log" 2>&1 || { pg_stop; return 1; }
  python3 - "$PGD" <<'PG_OWNER'
import json,os,sys
from pathlib import Path
p=Path(sys.argv[1]).resolve();(p/'.resource-owner.json').write_text(json.dumps(dict(version=1,path=str(p.absolute()),uid=os.getuid())))
PG_OWNER
  python3 "$D/sup/preparation_stage.py" "$S" postgres-start 90 "$PGBIN/pg_ctl" -D "$PGD" -l "$w/pg.log" -w -t 60 -o "-p $port -c listen_addresses=127.0.0.1 -c unix_socket_directories=$w/pgsocket -c shared_buffers=64MB -c max_connections=60 -c fsync=off -c synchronous_commit=off -c full_page_writes=off" start > /dev/null 2>&1 || { pg_stop; return 1; }
  "$PGBIN/createdb" -h 127.0.0.1 -p "$port" -U baloot_ci "baloot_tmp_prep${SLOT}" || { pg_stop; return 1; }
  python3 - "$w" "$port" "$SLOT" <<'DB_CAPABILITY'
import json,os,sys
from pathlib import Path
w=Path(sys.argv[1]).resolve()
(w/'disposable-db.json').write_text(json.dumps(dict(version=1,workspace=str(w),directory=str(w/'pgsocket'),database='baloot_tmp_prep'+sys.argv[3],port=int(sys.argv[2]),owner_uid=os.getuid())))
DB_CAPABILITY
  export DATABASE_URL="postgresql://baloot_ci:baloot_ci@127.0.0.1:$port/baloot_tmp_prep${SLOT}?schema=public"
  export BALOOT_DISPOSABLE_DATABASE=1  # explicit opt-in for test DB guards (supervisor 2026-10-30, #1745)
  export BALOOT_LOCAL_PG_PORT=$port
  return 0
}
