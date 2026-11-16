# Task-derived state never outlives its exact publisher without retained custody.
task_producer_run() {
  [ "${BALOOT2_SHADOW:-1}" = 0 ] || return 1
  if [ -z "${W:-}" ]; then
    W=$(mktemp -d "$D/baloot-runs/prep$SLOT.XXXX") || return 1
    resource_lease "$W" owner || return 1
    mkdir "$W/repo" || return 1
  fi
}

task_pr_publish() { # Explicit target; retain the caller's private PR context.
  local target=$1 caller_pr=${fixpr:-${adopt:-${_initial_disposition_pr:-}}};shift
  local fixpr=$target adopt="" _initial_disposition_pr="" TASK_LEASE_RECORD=""
  local CLAIM_GENERATION=${CLAIM_GENERATION:-} temporary=0 rc=1
  [ "${BALOOT2_SHADOW:-1}" = 0 ] || return 1
  if [ "$caller_pr" != "$target" ] || [ -z "$CLAIM_GENERATION" ]; then
    CLAIM_GENERATION="";claim_pr "$target" || return 1;temporary=1
  fi
  if ! claim_fence "$target" || ! task_producer_run;then
    [ "$temporary" = 0 ] || release_pr "$target"
    return 1
  fi
  # All actual metadata children inherit the same owned run SH descriptor.
  # No clone/network has been licensed merely by allocating this directory.
  if [ "$1" = gh ]; then shift;set -- bash -c 'gh "$@"' _ "$@";fi
  local -a args=(--state "$S" --pr "$target" --host "${BALOOT_HOST:-khalidWorks}" --pid $$ --generation "$CLAIM_GENERATION")
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ];then
    args=(--state "$KW_S" --pr "$target" --host sknana --pid $$ --generation "$CLAIM_GENERATION" --ssh "$KW_SSH")
  fi
  ( cd "$W/repo" || exit 1
    task_effect "$target" publish python3 "$(task_code_root)/sup/lease-publish.py" "${args[@]}" -- "$@"
  );rc=$?
  # Exact UUID/holder release cannot delete a foreign/new-generation claim.
  [ "$temporary" = 0 ] || release_pr "$target"
  return "$rc"
}

task_projection_identity() {
  [ -n "${TASK_LEASE_RECORD:-}" ] || return 1
  printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;r=json.load(sys.stdin);print(r["task_code"],r["generation"])'
}

task_projection_register() {
  local sid generation
  read -r sid generation < <(task_projection_identity) || return 1
  [ -n "$sid" ] && [ -n "$generation" ] || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ];then
    # Worker capture/registration is wired only through the actual Task GO
    # bridge; an unsupported installed worker cannot publish an unowned copy.
    local worker_holder
    worker_holder=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import hashlib,json,sys;r=json.load(sys.stdin);print(json.dumps(dict(task_code=r["task_code"],generation=r["generation"],host=r["host"],identity={k:r["identity"][k] for k in ("pid","boot","created")},packet_sha256=hashlib.sha256(r["packet"].encode()).hexdigest(),slot=int(sys.argv[1]),pr=r.get("pr"))))' "$SLOT") || return 1
    task_effect "${fixpr:-${adopt:-${newpr:-}}}" projection python3 -B "$(task_code_root)/sup/task_close/worker_transport.py" capture "$S" "$KW_S" "$KW_SSH" "$worker_holder" "$@"
  else task_lease projection-register "$sid" "$generation" "$@" >/dev/null;fi
}

task_working() {
  local pr=$1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ];then
    task_producer_run || return 1
    ( cd "$W/repo" || exit 1
      task_effect "$pr" projection python3 -B "$(task_code_root)/sup/task_close/worker_transport.py" working "$S" "$KW_S" "$KW_SSH" "$pr" "$$" "${CLAIM_GENERATION:-}" "$SLOT"
    )
  else task_lease projection-working "$pr" "$$" "${CLAIM_GENERATION:-}" >/dev/null;fi
}

task_projection_exit() {
  local pr sid generation
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ];then
    # Captured worker files remain until an authenticated immutable terminal
    # plan is applied. Exit cannot drop the only evidence of their generation.
    task_projection_flush
    return
  fi
  for pr in ${fixpr:-} ${adopt:-} ${newpr:-};do
    task_lease projection-working-cleanup "$pr" "$$" "${CLAIM_GENERATION:-}" >/dev/null || log "Task working projection retained for exact reconciliation: #$pr"
  done
  if [ -n "${TASK_LEASE_RECORD:-}" ];then
    read -r sid generation < <(task_projection_identity) || return 1
    task_lease projection-cleanup "$sid" "$generation" "claims/slot$SLOT" "task-lease-slot$SLOT.json" >/dev/null || log "Task slot projections retained for exact reconciliation"
  fi
}

task_projection_flush() {
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  python3 -B "$(task_code_root)/sup/task_close/worker_transport.py" flush "$S" "$KW_S" "$KW_SSH" || log "Task worker retirement is held; retained evidence requires reconciliation"
}
