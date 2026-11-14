task_incident() { # reason, invocation/task starting commit; preserve each task once, never overwrite an earlier incident.
  local reason=$1 base=${2:-${TASK_START_HEAD:-origin/main}} recovery path rc=0
  [ -z "${TASK_INCIDENT:-}" ] || return 0
  recovery=$(mktemp -d "$S/task-incident-slot${SLOT:-unknown}.XXXXXX") || return 1
  git diff --binary "$base" > "$recovery/work.patch" || rc=1
  git diff --binary --cached "$base" > "$recovery/index.patch" || rc=1
  if [ "$(git rev-list --count "$base..HEAD")" != 0 ]; then git bundle create "$recovery/history.bundle" HEAD "^$base" > "$recovery/bundle.log" 2>&1 || rc=1; fi
  git ls-files --others --exclude-standard -z > "$recovery/untracked.list" || rc=1
  tar --null -T "$recovery/untracked.list" -cf "$recovery/untracked.tar" 2> "$recovery/tar.log"
  [ "$?" -le 1 ] || rc=1  # GNU tar 1: a live file changed during capture; retain and identify the snapshot.
  mkdir "$recovery/logs" || rc=1
  for path in "$W"/*.log "$W"/*.out "$W"/*.md .autopilot/*.md .autopilot/*.json .autopilot/*.txt .autopilot/*.log; do
    [ ! -f "$path" ] || cp "$path" "$recovery/logs/$(basename "$path")" || rc=1
  done
  path=${PRIO_TAKEN:-${PRIO_FILE:-}}
  if [ -n "$path" ] && [ -s "$path" ]; then cp "$path" "$recovery/packet.md" || rc=1
  elif [ -s .autopilot/task-packet.md ]; then cp .autopilot/task-packet.md "$recovery/packet.md" || rc=1; fi
  printf 'reason: %s\nbase: %s\nhead: %s\nworktree: %s\nrun: %s\nhost: %s\ncapture_rc: %s\n' "$reason" "$base" "$(git rev-parse HEAD)" "$PWD" "$W" "${BALOOT_HOST:-khalidWorks}" "$rc" > "$recovery/incident"
  path="$S/ESCALATE-task-${recovery##*/}"
  printf 'TASK RECOVERY: %s; recovery=%s; pr=%s\n' "$reason" "$recovery" "${fixpr:-${adopt:-${newpr:-}}}" > "$recovery/escalation"
  ln "$recovery/escalation" "$path" || return 1
  if [ -z "${fixpr:-${adopt:-}}" ] && [ -s "$recovery/packet.md" ]; then
    python3 - "$D/sup" "$S" "$recovery/packet.md" "$reason" "$recovery" <<'TERMINAL_HOLD' || return 1
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from task_terminal import hold
from task_custody import code
raw=Path(sys.argv[3]).read_bytes()
try:code(raw.decode())
except ValueError:pass # unbound recovery remains escalated; no task identity can be reselected
else:
    import fcntl
    with (Path(sys.argv[2])/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);hold(sys.argv[2],raw,sys.argv[4],sys.argv[5])
TERMINAL_HOLD
  fi
  TASK_INCIDENT=$recovery
  log "task requires recovery: $reason; retained $recovery"
  case "$reason" in
    existing-pr-*-OUTSIDE_SANDBOX_VERIFICATION) ;; # Pilot-owned verification custody, not a supervisor request.
    *) wake_sup "task-${recovery##*/}" "Incomplete task: $reason. Durable incident $path" ;;
  esac
  return "$rc"
}
