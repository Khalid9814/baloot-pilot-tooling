setup_tree() { # Cache prerequisites by selected dependency/schema tree, not the clone default branch.
  local setup_key flutter_cmd setup_port
  setup_key=$(git ls-tree -r HEAD -- package.json package-lock.json apps/api/package.json apps/api/package-lock.json apps/api/prisma prisma apps/mobile/pubspec.yaml apps/mobile/pubspec.lock | sha256sum | cut -d' ' -f1) || return 1
  if [ "$(cat "$W/setup-tree" 2>/dev/null)" = "$setup_key" ]; then
    # gpush runs in a command substitution. Restore disposable DB exports if it
    # refreshed setup in that subshell; never source executable environment text.
    setup_port=$(cat "$W/setup-db-port" 2>/dev/null) || return 1
    if [ -n "$setup_port" ]; then
      [[ "$setup_port" =~ ^[0-9]+$ ]] && [ "$setup_port" -ge $((56400 + SLOT * 10)) ] && [ "$setup_port" -le $((56409 + SLOT * 10)) ] || return 1
      PGD="$W/pgdata"
      export BALOOT_LOCAL_PG_PORT=$setup_port BALOOT_DISPOSABLE_DATABASE=1
      export DATABASE_URL="postgresql://baloot_ci:baloot_ci@127.0.0.1:$setup_port/baloot_tmp_prep${SLOT}?schema=public"
    else
      unset DATABASE_URL BALOOT_LOCAL_PG_PORT
    fi
    return 0
  fi
  pg_stop
  # Supervisor 2026-10-30 (owner approved): node_modules comes from the shared hard-link cache (nm-cache.sh: 5 s instead of 76 s / 80 CPU-s / 1.9 GB per run);
  # a cache miss or any cache problem falls back to the same plain npm ci as before.
  python3 "$D/sup/preparation_stage.py" "$S" install 600 bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || { sleep 20; python3 "$D/sup/preparation_stage.py" "$S" install 600 bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1; } || bail "npm ci failed: $(grep -a -m2 -E 'ERR!|ENOSPC' "$W/npm-ci.log" | tr '\n' ' ' | head -c 200)"
  # Baloot port: apps/api has its own package-lock (Aqar had admin-web); same shared cache, a miss falls back to npm ci.
  python3 "$D/sup/preparation_stage.py" "$S" install 600 bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || bail "apps/api npm ci failed for the selected tree"
  # Lesson 233 (#1720 04:37Z: the heavy gate's affected-Dart lane failed closed on a missing apps/mobile/.dart_tool/package_config.json,
  # an environment gap that then cost a Codex fix round): resolve the Flutter dependencies (from the committed pubspec.lock) like npm ci.
  flutter_cmd=$(command -v flutter || true)
  [ -n "$flutter_cmd" ] || { [ ! -x "${FLUTTER_ROOT:-/nonexistent}/bin/flutter" ] || flutter_cmd=$FLUTTER_ROOT/bin/flutter; }
  if [ -f "$W/repo/apps/mobile/pubspec.yaml" ] && [ -n "$flutter_cmd" ]; then
    (cd "$W/repo/apps/mobile" && timeout 600 "$flutter_cmd" pub get --enforce-lockfile) > "$W/pub-get.log" 2>&1 \
      || { sleep 20; (cd "$W/repo/apps/mobile" && timeout 600 "$flutter_cmd" pub get --enforce-lockfile) >> "$W/pub-get.log" 2>&1; } \
      || bail "flutter pub get failed for the selected tree (see $W/pub-get.log)"
    export BALOOT_FLUTTER_OUTPUTS="$W/flutter-outputs.json"
    python3 "${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}/gate_flutter_outputs.py" "$W/repo" "$BALOOT_FLUTTER_OUTPUTS" || bail "Flutter generated outputs unavailable"
  fi
  if pg_start "$W" && python3 "$D/sup/preparation_stage.py" "$S" migration 300 npm --prefix apps/api run db:migrate:deploy > "$W/pg-migrate.log" 2>&1; then
    printf '%s\n' "LOCAL DATABASE (supervisor, owner-approved 2026-10-30): a disposable PostgreSQL 18 for THIS run only is ready and migrated. DATABASE_URL is exported (database baloot_tmp_prep${SLOT} on 127.0.0.1:${BALOOT_LOCAL_PG_PORT}, same user/password as CI). This owner-approved throwaway cluster satisfies MACHINE-BOUNDARIES for this run (it is not 5432; it replaces the 5433 baloot_tmp_* server, which you cannot log in to). Run the DB-backed vitest files you add or change against it before you commit (same commands as CI's Quality gates, e.g. npx vitest run --project product <files>), and fix failures at the root. Never use any other database." > .autopilot/local-db.md
    log "local PostgreSQL ready on 127.0.0.1:$BALOOT_LOCAL_PG_PORT"
  else
    pg_stop; unset DATABASE_URL BALOOT_LOCAL_PG_PORT; rm -f .autopilot/local-db.md
    log "local PostgreSQL unavailable (see $W/pg*.log); continuing without it"
  fi
  printf '%s\n' "${BALOOT_LOCAL_PG_PORT:-}" > "$W/setup-db-port"
  printf '%s\n' "$setup_key" > "$W/setup-tree"
}

