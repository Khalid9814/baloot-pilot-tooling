task_lease() {
  local op=$1 context=""; shift
  case "$op" in
    reserve|update|initial-save|initial-next|initial-start|initial-result|initial-hold|initial-done) op="$op-task-v1" ;;
  esac
  if [ -n "${TASK_LEASE_RECORD:-}" ]; then
    context=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;r=json.load(sys.stdin);print(json.dumps(dict(task_code=r["task_code"],generation=r["generation"],host=r["host"],identity={k:r["identity"][k] for k in ("pid","boot","created")})))') || return 1
  fi
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local quoted; printf -v quoted '%q ' "$@"
    local context_arg; printf -v context_arg '%q' "$context"
    $KW_SSH "TASK_CUSTODY_CONTEXT=$context_arg python3 '${KW_S%/baloot-state}/sup/task_custody.py' '$op' '$KW_S' $quoted"
  else TASK_CUSTODY_CONTEXT="$context" TASK_RECOVERY_PID="$$" python3 "$(task_code_root)/sup/task_custody.py" "$op" "$S" "$@"; fi
}
task_release() {
  local packet=${PRIO_TAKEN:-${PRIO_FILE:-}} record sid generation
  if [ -z "${TASK_LEASE_RECORD:-}" ] && [ -s "$S/task-lease-slot$SLOT.json" ]; then
    TASK_LEASE_RECORD=$(python3 - "$S/task-lease-slot$SLOT.json" "$$" <<'LEASE_RECORD'
import json,sys
r=json.load(open(sys.argv[1]))
if r['identity']['pid']==int(sys.argv[2]):print(json.dumps(r))
LEASE_RECORD
    )
  fi
  [ -n "${TASK_LEASE_RECORD:-}" ] || return 0
  sid=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;print(json.load(sys.stdin)["task_code"])') || return 1
  generation=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;print(json.load(sys.stdin)["generation"])') || return 1
  if [ -n "${newpr:-}" ]; then task_lease update "$sid" "$generation" "{\"phase\":\"bound\",\"pr\":$newpr}" >/dev/null
  elif [ -n "${TASK_INCIDENT:-}" ]; then task_lease update "$sid" "$generation" "{\"phase\":\"terminal-held\",\"incident\":\"$TASK_INCIDENT\"}" >/dev/null
  elif [ -n "${TASK_START_HEAD:-}${TASK_HAS_EFFECTS:-}" ]; then task_lease update "$sid" "$generation" '{"phase":"recovery-required"}' >/dev/null
  else task_lease update "$sid" "$generation" '{"phase":"recovery-required"}' >/dev/null; fi
  # Exact registered projection cleanup occurs before claim release at EXIT.
}
packet_reserve() { # Serialize only packet reservations; PR selection uses claim.sh.
  local source=$1 family=${2:-} dest snap
  task_lease reconcile selected < "$source" >/dev/null || return 1
  export TASK_OWNER_PID=$$
  local PACKET_RESERVATION_SOURCE=$1
  local PACKET_ADMISSION_GATES=""
  (
    flock -w 30 6 || exit 1
    if [ -z "${DED:-}" ] && [ -n "$(find "$S/pause-new-prs" -mmin -360 2>/dev/null)" ]; then
      case "${source##*/}" in 00-*.md|01-*.md) ;; *) exit 1 ;; esac
    fi
    local custody identity
    identity=$(python3 -c 'import json,os,psutil,time;from pathlib import Path;print(json.dumps(dict(pid=int(os.environ["TASK_OWNER_PID"]),boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),created=psutil.Process(int(os.environ["TASK_OWNER_PID"])).create_time(),observed=time.time())))') || exit 1
    custody=$(task_lease reserve "${BALOOT_HOST:-khalidWorks}" "$$" "$identity" < "$source") || exit 1
    TASK_LEASE_RECORD=$custody
    printf '%s\n' "$custody" > "$S/task-lease-slot$SLOT.json" || exit 1
    dest=$(mktemp "$S/priority-task.inflight-slot$SLOT-${source##*/}.XXXXXX.md") || exit 1
    mv -T "$source" "$dest" || { rm -f "$dest"; exit 1; }
    snap=$(mktemp "$S/.reserved.XXXXXX") || exit 1
    cp "$dest" "$snap" || exit 1
    if ! packet_admit "$dest" "$family" || ! cmp -s "$dest" "$snap"; then
      if [ -n "${PACKET_ADMISSION_GATES:-}" ] && cmp -s "$dest" "$snap"; then
        { head -1 "$dest"; printf 'GATE-MERGED: %s\n' "$PACKET_ADMISSION_GATES"; tail -n +2 "$dest" | sed '/^GATE-MERGED:/d'; } > "$snap" || exit 1
        retry_envelope "$snap" "$dest" > "$snap.issued" && mv "$snap.issued" "$snap" || exit 1
      fi
      # Return the original bytes if an admission tool changed its input.
      if [ ! -e "$source" ]; then mv -T "$snap" "$source"
      else queue_publish "$(rq_dir "$snap")/00-admission-held-slot$SLOT-$(basename "$dest")" < "$snap"; fi
      rm -f "$snap" "$dest"
      local lease_sid lease_generation
      lease_sid=$(printf '%s' "$custody" | python3 -c 'import json,sys;print(json.load(sys.stdin)["task_code"])') || exit 1
      lease_generation=$(printf '%s' "$custody" | python3 -c 'import json,sys;print(json.load(sys.stdin)["generation"])') || exit 1
      TASK_LEASE_RECORD=$custody
      task_projection_register "task-lease-slot$SLOT.json" "${dest##*/}" || exit 1
      task_lease projection-cleanup "$lease_sid" "$lease_generation" "task-lease-slot$SLOT.json" "${dest##*/}" >/dev/null || exit 1
      task_lease update "$lease_sid" "$lease_generation" '{"phase":"released"}' >/dev/null || exit 1
      exit 1
    fi
    rm -f "$snap"
    chmod 400 "$dest" || exit 1
    task_projection_register "task-lease-slot$SLOT.json" "${dest##*/}" || exit 1
    printf '%s\n' "$dest"
  ) 6> "$D/.prep-packet.lock"
}
