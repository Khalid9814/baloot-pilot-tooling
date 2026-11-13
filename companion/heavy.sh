#!/bin/bash
# Owner rule (2026-10-26): at most 2 heavy test runs (full API suite, full Flutter suite, real-Postgres suites) at once on this machine.
# Synchronous usage stays: heavy.sh <command> [args...]
# Async usage: heavy.sh submit <command> [args...], then heavy.sh status|wait <job-id>.

LOCK_PREFIX="/tmp/baloot-heavy-"
JOB_ROOT="${BALOOT_HEAVY_JOB_DIR:-/tmp/baloot-heavy-jobs}"
SCRIPT_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
WORKER_PATH="$(dirname "$SCRIPT_PATH")/devtools/heavy_run.py"

usage() {
  cat >&2 <<'EOF'
Usage:
  heavy.sh <command> [args...]       Run through one of two slots (verified descendants reuse it).
  heavy.sh submit <command> [args...] Submit asynchronously and print a job id.
  heavy.sh status <job-id>            Print the job state, command, and exit code.
  heavy.sh wait <job-id>              Wait for completion, print its log, and return its exit code.
  heavy.sh --qualify [submit] [--] <command> [args...]
    Wait up to 20 min under a slot for load1 < 14 and no .loadhold (or BALOOT_QUALIFY=1).
    Exit 75 = INVALID_SUSPENDED; 76 = INVALID_UNKNOWN; raw child 75/76 maps to 77.
    Every attempt has a receipt.json; an invalid attempt requires a new run, never evidence.
EOF
}

valid_job_id() {
  [[ "$1" =~ ^[A-Za-z0-9._-]+$ ]]
}

job_dir() {
  printf '%s/job-%s' "$JOB_ROOT" "$1"
}

write_state() {
  local directory="$1"
  local state="$2"
  printf '%s\n' "$state" > "$directory/state.tmp"
  mv -f "$directory/state.tmp" "$directory/state"
}

show_status() {
  local id="$1"
  local directory state command exit_code pid
  if ! valid_job_id "$id"; then
    printf 'invalid job id: %s\n' "$id" >&2
    return 2
  fi
  directory="$(job_dir "$id")"
  if [[ ! -d "$directory" || ! -f "$directory/state" ]]; then
    printf 'unknown job id: %s\n' "$id" >&2
    return 1
  fi
  state="$(cat "$directory/state")"
  if [[ "$state" == "queued" || "$state" == "running" ]] && [[ -f "$directory/pid" ]]; then
    pid="$(cat "$directory/pid")"
    if [[ "$pid" =~ ^[0-9]+$ ]] && ! kill -0 "$pid" 2>/dev/null; then
      write_state "$directory" "lost"
      state="lost"
    fi
  fi
  command="$(cat "$directory/command" 2>/dev/null || printf '(unavailable)')"
  exit_code="pending"
  if [[ -f "$directory/exit-code" ]]; then
    exit_code="$(cat "$directory/exit-code")"
  fi
  printf 'job_id=%s\nstate=%s\ncommand=%s\nexit_code=%s\nlog=%s\nreceipt=%s\n' \
    "$id" "$state" "$command" "$exit_code" "$directory/output.log" "$directory/receipt.json"
}

run_worker() {
  local id="$1"
  shift
  local directory rc
  directory="$(job_dir "$id")"
  # The observer owns admission and keeps a reference through receipt completion.
  # Do not truncate lock files here: they contain the live ownership credential.
  python3 -B "$WORKER_PATH" "$directory" auto "$LOCK_PREFIX" "$@"
  rc=$?
  # A pending/missing receipt after a crashed worker is infrastructure-invalid.
  python3 -B "$(dirname "$WORKER_PATH")/heavy_receipts.py" "$directory" "$rc"
  rc=$?
  if [[ "$rc" -ne 0 && "$rc" -ne 75 && "$rc" -ne 76 && ! -f "$directory/receipt.json" ]]; then
    rc=76
  fi
  printf '%s\n' "$rc" > "$directory/exit-code.tmp"
  mv -f "$directory/exit-code.tmp" "$directory/exit-code"
  case "$rc" in
    0) write_state "$directory" "succeeded" ;;
    75) write_state "$directory" "INVALID_SUSPENDED" ;;
    76) write_state "$directory" "INVALID_UNKNOWN" ;;
    *) write_state "$directory" "failed" ;;
  esac
  return "$rc"
}

initialize_job() {
  mkdir -p "$JOB_ROOT" || return 1
  id="$(date -u +%Y%m%dT%H%M%S)-$$-${RANDOM}"
  directory="$(job_dir "$id")"
  mkdir -m 700 "$directory" || return 1
  printf '%q ' "$@" > "$directory/command"
  : > "$directory/output.log"
  write_state "$directory" "queued"
}

submit_job() {
  shift
  if [[ "${1:-}" == "--qualify" ]]; then
    export BALOOT_QUALIFY=1
    shift
    [[ "${1:-}" == "--" ]] && shift
  fi
  [[ "${1:-}" == "--" ]] && shift
  if [[ "$#" -eq 0 ]]; then
    usage
    return 2
  fi
  local id directory worker_pid
  initialize_job "$@" || return 1
  "$SCRIPT_PATH" __run-job "$id" "$@" </dev/null >/dev/null 2>&1 &
  worker_pid=$!
  printf '%s\n' "$worker_pid" > "$directory/pid"
  # Preserve ancestry until inheritance is checked AND the observer has its own
  # session. Independent queued jobs acknowledge before waiting for a free slot.
  while [[ ! -f "$directory/admission-checked" ]] && kill -0 "$worker_pid" 2>/dev/null; do
    sleep 0.02
  done
  printf 'job_id=%s\nstate=queued\ncommand=%s\n' "$id" "$(cat "$directory/command")"
}

wait_job() {
  local id="$1"
  local directory state last_state exit_code
  if ! valid_job_id "$id"; then
    printf 'invalid job id: %s\n' "$id" >&2
    return 2
  fi
  directory="$(job_dir "$id")"
  if [[ ! -d "$directory" || ! -f "$directory/state" ]]; then
    printf 'unknown job id: %s\n' "$id" >&2
    return 1
  fi
  last_state=""
  while :; do
    state="$(cat "$directory/state")"
    if [[ "$state" == "queued" || "$state" == "running" ]] && [[ -f "$directory/pid" ]]; then
      local worker_pid
      worker_pid="$(cat "$directory/pid")"
      if [[ ! "$worker_pid" =~ ^[0-9]+$ ]] || ! kill -0 "$worker_pid" 2>/dev/null; then
        write_state "$directory" "lost"
        state="lost"
      fi
    fi
    if [[ "$state" != "$last_state" ]]; then
      printf 'job_id=%s state=%s\n' "$id" "$state"
      last_state="$state"
    fi
    case "$state" in
      succeeded|failed|INVALID_SUSPENDED|INVALID_UNKNOWN|lost) break ;;
      queued|running) sleep 1 ;;
      *) printf 'unknown state for job %s: %s\n' "$id" "$state" >&2; return 125 ;;
    esac
  done
  if [[ "$state" == "lost" ]]; then
    printf 'job_id=%s exit_code=125 (worker disappeared before recording completion)\n' "$id"
    return 125
  fi
  exit_code="$(cat "$directory/exit-code" 2>/dev/null)"
  if [[ ! "$exit_code" =~ ^[0-9]+$ ]]; then
    printf 'job_id=%s exit_code=125 (completion record is unavailable)\n' "$id"
    return 125
  fi
  printf 'job_id=%s state=%s exit_code=%s command=%s\n' \
    "$id" "$state" "$exit_code" "$(cat "$directory/command")"
  cat "$directory/output.log"
  return "$exit_code"
}

if [[ "${1:-}" == "--qualify" ]]; then
  export BALOOT_QUALIFY=1
  shift
  [[ "${1:-}" == "--" ]] && shift
fi

if [[ "${1:-}" == "__run-job" ]]; then
  shift
  if [[ "$#" -lt 2 ]]; then
    exit 2
  fi
  id="$1"
  shift
  directory="$(job_dir "$id")"
  # Keep the tracked PID through detachment, observation and terminal completion;
  # no completion-writing shell may remain in the submitter's session.
  exec python3 -B "$WORKER_PATH" "$directory" async "$LOCK_PREFIX" "$@" > "$directory/output.log" 2>&1
fi

case "${1:-}" in
  submit)
    submit_job "$@"
    exit $?
    ;;
  status)
    if [[ "$#" -eq 2 ]]; then
      show_status "$2"
      exit $?
    fi
    ;;
  wait)
    if [[ "$#" -eq 2 ]]; then
      wait_job "$2"
      exit $?
    fi
    ;;
esac

if [[ "$#" -eq 0 ]]; then
  usage
  exit 2
fi

# Synchronous commands use the same observation/receipt path as queued commands.
initialize_job "$@" || exit 1
printf '%s\n' "$$" > "$directory/pid"
run_worker "$id" "$@"
exit $?
