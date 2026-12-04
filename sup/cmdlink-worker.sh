#!/bin/bash
# cmdlink.sh — runs ON sknana (WSL). Pull-based command channel from khalidWorks (owner order 2026-11-05:
# «نربط سكنانا بخالد بحيث لو قطع ... يعالجه»). No new ports/sudo/keys: reuses link.sh's existing ssh key to kW.
# khalidWorks drops ~/work/codex-tasks/sknana-cmd/<id>.cmd (one line); this loop takes it, runs ONLY an allowlisted
# handler, and copies <id>.out back. Every 20 s.
d=/home/khalid/work/codex-tasks
R=khalid@192.168.100.100
K=/home/khalid/.ssh/id_ed25519_khalidworks
SSH="timeout 180 ssh -i $K -p 2222 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3"
SCP="timeout 180 scp -q -i $K -P 2222 -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 -o ServerAliveCountMax=3"
RC=/home/khalid/work/codex-tasks/sknana-cmd
log=$d/cmdlink.log
export PATH=/home/khalid/.npm-global/bin:/home/khalid/.local/bin:/home/khalid/.nvm/versions/node/v24.21.0/bin:$PATH:/mnt/c/Windows/System32/WindowsPowerShell/v1.0:/mnt/c/Windows/System32
mkdir -p $d/cmd-out
exec 9>$d/.cmdlink.lock; flock -n 9 || exit 0   # single instance

# Claude 2026-11-06: under systemd the WSLInterop binfmt is absent (Exec format error); run Windows binaries via /init
# with the newest interop socket. Owner: «المفترض ... يصير لك وصول له عن طريق خالد».
ps1() {
  local P=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
  [ -n "${WSL_INTEROP:-}" ] || export WSL_INTEROP=$(ls -t /run/WSL/*_interop 2>/dev/null | head -1)
  "$P" "$@" 2>/dev/null || /init "$P" "$@"
}
valid_task() { [[ "$1" =~ ^[a-z0-9][a-z0-9.-]{0,120}$ ]]; }
AP3_COUPLED_TOOLING=(
  devtools/common.py devtools/flutter_machine.py devtools/gate.py devtools/gate_dart_inputs.py
  devtools/gate_dart_refs.dart devtools/gate_failures.py devtools/gate_flutter_outputs.py
  devtools/gate_import_refs.cjs devtools/gate_run_manifest.py devtools/gate_slots.py devtools/gate_slot_run.py
  devtools/gate_speed.py devtools/gate_test_inputs.py devtools/gate_workflow_inputs.py
  devtools/gate_workflow_refs.cjs devtools/mainsync.py devtools/overlap-claim-paths.json
  devtools/overlap-released-paths.json devtools/overlap-retired-claims.json devtools/overlap-stacks.json
  devtools/overlap_claim_paths.py devtools/overlap_retirements.py devtools/overlapcheck.py
  devtools/post_packet.py devtools/resource_lifetime.py devtools/workflow_classification.py
  devtools/workflow_composites.py devtools/wt.py conductor/common.py conductor/tracker.py
)
ap3_coupled_tooling() {  # args: paths under codex-tasks; success when one is a member or undecidable
  local verdict
  verdict=$(python3 -c '
import sys
from pathlib import Path
root, count, *rest = sys.argv[1:]
targets, members = rest[:int(count)], rest[int(count):]
if not members:
    raise SystemExit(2)
def place(name):
    path = Path(root + "/" + name)
    try:
        return path.resolve(strict=True)
    except FileNotFoundError:
        return path.resolve()
def same(where, member):
    return where == member or (where.is_file() and member.is_file() and where.samefile(member))
coupled = {place(member) for member in members}
print("coupled" if any(same(place(t), m) for t in targets for m in coupled) else "independent")
' "$d" "$#" "$@" "${AP3_COUPLED_TOOLING[@]}" 2>/dev/null) || return 0
  [ "$verdict" != independent ]
}
ap3_safe_sync_destinations() {
  local path target parent
  for path in "$@"; do
    target="$d/$path"
    parent=${target%/*}
    while [ "$parent" != "$d" ] && [ "$parent" != "/" ]; do
      [ ! -L "$parent" ] || return 1
      parent=${parent%/*}
      [ -n "$parent" ] || parent=/
    done
    if [ -L "$target" ] || {
      [ -e "$target" ] && {
        [ ! -f "$target" ] || [ "$(stat -c %h -- "$target")" != 1 ]
      }
    }; then
      return 1
    fi
  done
}

# One inventory drives both the transferred archive and content/type verification.
# Runtime state is deliberately outside this code inventory.
# BEGIN cmdlink sync payload
_cmdlink_payload="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cmdlink/sync-payload.sh"
  _cmdlink_payload_hash=$(sha256sum "$_cmdlink_payload" | cut -d' ' -f1)
  [ "$_cmdlink_payload_hash" = \
    "80746632bf90a4aa90495409783271ca5e15c0eafd35239b6ff3d16edd6e23f6" ] || {
    echo 'cmdlink payload identity mismatch' >&2
    exit 1
  }
. "$_cmdlink_payload"
unset _cmdlink_payload
# END cmdlink sync payload

# Every SSH state operation has the same attested namespace as a service.
ap3_command() { python3 -c 'import shlex,sys;print(shlex.join(sys.argv[1:]))' "$@"; }
ap3_remote() {
  local command=$1 wrapped
  wrapped=$(ap3_command python3 "${d%/codex-tasks}/baloot-autopilot3/sup/sync_dispatch.py" "$command")
  $SSH "$R" "$wrapped"
}

ap3_sync_code() (
  set -euo pipefail
  local stage remote_cmd rc
  stage=$(mktemp -d "$d/.ap3-sync.XXXXXX") || exit 1
  trap 'rm -rf "$stage"' EXIT
  remote_cmd=$(ap3_command python3 -c "$AP3_SYNC_PY" pack "${d%/codex-tasks}")
  ap3_remote "$remote_cmd" > "$stage/code.tar" || { rc=$?; echo "remote code pack/transport failed rc=$rc" >&2; exit "$rc"; }
  python3 -c "$AP3_SYNC_PY" install "${d%/codex-tasks}" "$stage/code.tar"
)

# Capacity is observation, never shared governor authority or a sync gate.
AP3_CAPACITY_PY=$(cat <<'PY'
import json, os, sys, tempfile, time
from pathlib import Path
mode, directory, host = sys.argv[1:]
root = Path(directory)
if host not in ('khalidWorks', 'sknana'):
    raise ValueError('unknown capacity host')
if mode == 'read':
    def read(name):
        try: return (root/name).read_text()
        except FileNotFoundError: return None
    print(json.dumps(dict(host=host, observed_ns=time.time_ns(),
                          load=read('load-level'), governor=read('watchdog/gov.json'))))
elif mode == 'write':
    value = json.load(sys.stdin)
    if (not isinstance(value, dict) or value.get('host') != host or
            type(value.get('observed_ns')) is not int or
            any(value.get(key) is not None and not isinstance(value[key], str) for key in ('load','governor'))):
        raise ValueError('invalid capacity observation')
    dest = root/'host-capacity'
    if dest.is_symlink(): raise ValueError('symlink capacity destination')
    dest.mkdir(exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.capacity-', dir=dest)
    try:
        with os.fdopen(fd, 'w') as output:
            json.dump(value, output); output.flush(); os.fsync(output.fileno())
        os.replace(temp, dest/(host+'.json'))
    finally:
        if os.path.lexists(temp): os.unlink(temp)
else:
    raise ValueError('unknown capacity observation mode')
PY
)
ap3_sync_capacity() (
  set -euo pipefail
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state remote_cmd
  remote_cmd=$(ap3_command python3 -c "$AP3_CAPACITY_PY" read "$state" khalidWorks)
  ap3_remote "$remote_cmd" | python3 -c "$AP3_CAPACITY_PY" write "$state" khalidWorks
  remote_cmd=$(ap3_command python3 -c "$AP3_CAPACITY_PY" write "$state" sknana)
  python3 -c "$AP3_CAPACITY_PY" read "$state" sknana | ap3_remote "$remote_cmd"
)

ap3_state_sync() (
  set -euo pipefail
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state helper=${d%/codex-tasks}/baloot-autopilot3/sup/state_generation.py
  local stage remote_cmd
  stage=$(mktemp -d "$d/.state-sync.XXXXXX") || exit 1
  trap 'rm -rf "$stage"' EXIT
  python3 "$helper" baseline "$state" "$stage/baseline.json" sknana || { echo "state baseline failed rc=$?" >&2; exit 1; }
  remote_cmd=$(ap3_command python3 "$helper" snapshot "$state" khalidWorks)
  ap3_remote "$remote_cmd" > "$stage/incoming.json" || { echo "remote state snapshot failed rc=$?" >&2; exit 1; }
  python3 "$helper" exchange "$state" sknana < "$stage/incoming.json" > "$stage/exchange.json" || { echo "state reconciliation failed rc=$?" >&2; exit 1; }
  python3 -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1]))["pull"]))' "$stage/exchange.json" | python3 "$helper" install "$state" "$stage/baseline.json" > "$stage/installed.json" || { echo "local state install failed rc=$?" >&2; exit 1; }
  remote_cmd=$(ap3_command python3 "$helper" receive "$state")
  python3 - "$stage/exchange.json" "$stage/incoming.json" <<'STATE_PUSH' | ap3_remote "$remote_cmd" > "$stage/remote-installed.json" || { echo "remote state receive failed rc=$?" >&2; exit 1; }
import json,sys
print(json.dumps(dict(incoming=json.load(open(sys.argv[1]))['push'],baseline=json.load(open(sys.argv[2])))))
STATE_PUSH
  python3 "${helper%/*}/sync_result.py" record-peer "$state" "$stage/remote-installed.json" || { echo 'remote state acknowledgement failed' >&2; exit 1; }
)

# Capture phase stderr across subshells so every failed attempt has a durable
# diagnostic, including a silent SSH timeout or a failure publishing the receipt.
ap3_sync_step() {
  local phase=$1 err rc detail
  shift
  err=$(mktemp "$d/.sync-error.XXXXXX") || { AP3_SYNC_REASON="$phase: cannot create diagnostic file"; return 1; }
  if "$@" 2>"$err"; then
    cat "$err" >&2; rm -f "$err"; return 0
  else rc=$?; fi
  cat "$err" >&2
  detail=$(tail -c 3000 "$err")
  rm -f "$err"
  AP3_SYNC_REASON="$phase failed (rc=$rc): ${detail:-command returned no diagnostic}"
  printf 'SYNC-ERROR: %s\n' "$AP3_SYNC_REASON" >&2
  return "$rc"
}

ap3_sync_result() {
  local status=$1 requested_pr=${2:-} state=${d%/codex-tasks}/baloot-autopilot3/baloot-state generation helper result rc reason=${AP3_SYNC_REASON:-}
  helper=${d%/codex-tasks}/baloot-autopilot3/sup/sync_result.py
  [ -f "$helper" ] || { echo "sync receipt helper missing: $helper" >&2; return 1; }
  generation=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["generation"])' "$d/.ap3-current.json" 2>/dev/null) || generation=unknown
  if [ -n "${3:-}" ]; then result=$(python3 "$helper" publish "$state" "$status" "$generation" "$reason" "$requested_pr" "$3" "$4" "$5") || return 1
  elif [ -n "$requested_pr" ]; then result=$(python3 "$helper" publish "$state" "$status" "$generation" "$reason" "$requested_pr") || return 1
  else result=$(python3 "$helper" publish "$state" "$status" "$generation" "$reason") || return 1; fi
  rc=0
  printf '%s\n' "$result" | ap3_remote "python3 -c 'import json,sys;from pathlib import Path;sys.path.insert(0,\"${d%/codex-tasks}/baloot-autopilot3/sup\");from pr_lifecycle import save;save(Path(\"$state/sync-result.json\"),json.load(sys.stdin))'" || rc=$?
  # A failed transport still leaves the local failure receipt visible to the
  # supervisor in command output. Never print an undelivered success receipt.
  if [ "$rc" = 0 ] || [ "$status" != ok ]; then printf 'SYNC-RESULT: %s\n' "$result"; fi
  if [ "$rc" = 0 ] && [ "$status" = ok ]; then
    if python3 -c 'import json,sys;sys.exit(0 if json.load(sys.stdin)["status"]=="ok" else 1)' <<< "$result"; then
      echo 'SYNC-VERIFY OK'
    else echo 'SYNC-DEFERRED: transport complete; authority remains unresolved'; fi
  fi
  return "$rc"
}

# Exact release is central-to-worker authority, including absence. It must not
# push divergent worker evidence back to central through the periodic exchange.
ap3_exact_state() {
  local pr=$1 revision=$2 generation=$3 manifest=$4 remote_cmd
  local state=${d%/codex-tasks}/baloot-autopilot3/baloot-state helper=${d%/codex-tasks}/baloot-autopilot3/sup/sync_result.py
  remote_cmd=$(ap3_command python3 "$helper" export-exact "$state" "$pr" "$revision" "$generation")
  ap3_remote "$remote_cmd" > "$manifest" || return 1
  python3 "$helper" install-exact "$state" "$manifest" "$pr" "$revision" "$generation"
}

ap3_release_sync() (
  local pr=$1 revision=$2 generation=$3 stage
  AP3_SYNC_REASON=
  stage=$(mktemp -d "$d/.release-sync.XXXXXX") || return 1
  trap 'rm -rf "$stage"' EXIT
  if ap3_sync_step 'state directory' mkdir -p "${d%/codex-tasks}/baloot-autopilot3/baloot-state" &&
     ap3_sync_step 'code transfer/install' ap3_sync_code &&
     ap3_sync_step 'exact authority install' ap3_exact_state "$pr" "$revision" "$generation" "$stage/authority.json" &&
     ap3_sync_step 'exact sync receipt publication' ap3_sync_result ok "$pr" "$revision" "$generation" "$stage/authority.json"; then
    echo 'ap3-sync done'
  else
    ap3_sync_result failed "$pr" || true
    echo "SYNC-MISMATCH: $AP3_SYNC_REASON"
    return 1
  fi
)

ap3_state_decisions() {
  ap3_sync_step 'state exchange' ap3_state_sync || return 1
  ap3_sync_step 'decision inventory' env KW_SSH="$SSH $R" BALOOT_HOST=sknana bash "${d%/codex-tasks}/baloot-autopilot3/sup/decision-sync.sh"
}

ap3_sync() {
  local A3=${d%/codex-tasks}/baloot-autopilot3 _hd
  AP3_SYNC_REASON=
  ap3_sync_step 'state directory' mkdir -p "$A3/baloot-state" || return 1
  ap3_sync_step 'code transfer/install' ap3_sync_code || return 1
  ap3_state_decisions || return 1
  _hd=$(bash "$A3/sup/host-deps.sh" 2>/dev/null) || _hd=
  if [ -n "$_hd" ]; then
    ap3_sync_step 'host dependency observation' ap3_remote "cat > $A3/baloot-state/host-deps-sknana.txt.tmp && mv $A3/baloot-state/host-deps-sknana.txt.tmp $A3/baloot-state/host-deps-sknana.txt" <<< "$_hd" || return 1
  fi
  ap3_sync_capacity || echo 'WARN: host capacity observation unavailable' >&2
  echo 'STATE-TRANSPORT complete'
  echo 'ap3-sync done'
}

worker_runtime() { # Exact environment prep.sh will construct from BALOOT_BIN_DIR.
  local worker_bin=${BALOOT_BIN_DIR:-/home/khalid/.npm-global/bin:/home/khalid/.local/bin}
  local tool resolved
  for tool in node npm codex gh; do
    resolved=$(command -v "$tool") || { echo "worker runtime missing: $tool" >&2; return 1; }
    worker_bin="$worker_bin:$(dirname "$resolved")"
  done
  WORKER_BIN=$worker_bin
  export BALOOT_BIN_DIR="$WORKER_BIN"
  # The same resolver drives prep PG18 paths and continuing host observations.
  [ ! -f "${d%/codex-tasks}/baloot-autopilot3/sup/host_prerequisites.py" ] || python3 "${d%/codex-tasks}/baloot-autopilot3/sup/host_prerequisites.py" --json > "$d/worker-prerequisites.json"
  env PATH="$WORKER_BIN:/usr/local/bin:/usr/bin:/bin" timeout 30 bash -c 'set -e; node --version; npm --version; codex --version; gh --version' >/dev/null
}


run_handler() {  # $1 = full command line
  set -- $1
  case "$1" in
    status)
      date -u +%FT%TZ; cat /proc/loadavg; free -g | sed -n 2p
      echo "--- codex tasks (pid etimes task)"
      ps -eo pid=,etimes=,args= | awk '$3 ~ /codex$/ && $4=="exec"' | while read -r pid et rest; do
        t=$(printf '%s' "$rest" | grep -oE "$d/[a-z0-9.-]+-last\.md" | head -1); echo "$pid $et ${t##*/}"; done
      echo "--- gates"; ps -eo pid=,etimes=,args= | grep -F 'devtools/gate.py' | grep -v grep | cut -c1-160
      echo "--- link.sh"; ps -eo pid=,etimes=,args= | grep -F 'link.sh' | grep -v grep | cut -c1-120
      echo "--- windows memory GB free"; ps1 -NoProfile -Command "[math]::Round((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB,1)" 2>/dev/null
      ;;
    tail)
      valid_task "$2" || { echo "bad task name"; return; }
      tail -c 4000 "$d/$2-run.log" 2>&1; echo; ls -l --time-style=+%FT%T "$d/$2-run.log" 2>&1
      ;;
    kill-task)
      valid_task "$2" || { echo "bad task name"; return; }
      # exact match on the task's own -last.md output path; explicit PIDs only (never pkill -f)
      pids=$(ps -eo pid=,args= | awk -v p="$d/$2-last.md" 'index($0, p) && $2 ~ /codex$/ {print $1}')
      [ -n "$pids" ] || { echo "no running codex for $2"; return; }
      for p in $pids; do kids=$(ps -eo pid=,ppid= | awk -v pp=$p '$2==pp{print $1}'); echo "kill $p $kids"; kill $p $kids 2>&1; done
      ;;
    win-procs)
      ps1 -NoProfile -Command "Get-CimInstance Win32_Process | ? { \$_.CommandLine -match 'desktop-commander|DesktopCommander|desktopcommander' } | Select-Object ProcessId,Name,CommandLine | Format-List" 2>&1 | tr -d '\r' | head -60
      ;;
    ping) echo pong ;;
    push-out)
      # Claude 2026-11-07: copy a finished task's own output dir (<task>/) and <task>-libadmit.md to khalidWorks (Windows-side wsl calls time out)
      valid_task "$2" || { echo "bad task name"; return; }
      [ -d "$d/$2" ] || { echo "no output dir $2"; return; }
      ( cd "$d" && tar czf - "$2" $( [ -f "$2-libadmit.md" ] && echo "$2-libadmit.md" ) ) | $SSH $R "cd $d && tar xzf - && echo pushed-out $2" ;;
    dc-diag)
      # read-only: Desktop Commander Remote files only (never Downloads/Desktop); newest logs tailed
      for b in /mnt/c/Users/Ghala/AppData/Local/DesktopCommander /mnt/c/Users/Ghala/.desktop-commander /mnt/c/Users/Ghala/.claude-server-commander /mnt/c/Users/Ghala/AppData/Roaming/DesktopCommander; do
        [ -d "$b" ] || continue; echo "=== $b"
        find "$b" -maxdepth 4 -type f -not -path "*/node_modules/*" -printf "%TY-%Tm-%TdT%TH:%TM %s %p\n" 2>/dev/null | sort -r | head -25
        for f in $(find "$b" -maxdepth 4 -type f \( -name "*.log" -o -name "*.txt" -o -name "*.jsonl" -o -name "*.json" \) -not -path "*/node_modules/*" -mmin -60 -printf "%T@ %p\n" 2>/dev/null | sort -rn | head -4 | cut -d" " -f2-); do
          echo "--- tail $f"; tr -d "\r" < "$f" | tail -25 | cut -c1-300 | grep -viE "token|secret|password|key=|authorization"
        done
      done
      echo "=== DesktopCommander-Remote.cmd (secrets redacted)"; tr -d "\r" < /mnt/c/Users/Ghala/AppData/Local/DesktopCommander/Remote/DesktopCommander-Remote.cmd 2>&1 | sed -E "s/((token|key|secret|password|auth)[^=: ]*[=: ]+)[^ \"]+/\1<redacted>/Ig" | head -80 | cut -c1-240
      echo "=== dc-launch.log tail 60"; tr -d "\r" < /mnt/c/Users/Public/dc-launch.log 2>/dev/null | tail -60 | cut -c1-240 | sed -E "s/((token|key|secret|password|auth)[^=: ]*[=: ]+)[^ \"]+/\1<redacted>/Ig" ;;
    ap3-sync)
      if [ -n "${2:-}" ]; then
        [[ "$2" =~ ^[1-9][0-9]*$ && "${3:-}" =~ ^[0-9a-f]{64}$ && "${4:-}" =~ ^[0-9a-f]{64}$ ]] || {
          AP3_SYNC_REASON='invalid exact sync request: expected positive PR and SHA256 revision/generation'
          ap3_sync_result failed || true
          echo "SYNC-MISMATCH: $AP3_SYNC_REASON"; return 1;
        }
        ap3_release_sync "$2" "$3" "$4"; return $?
      fi
      if ap3_sync; then
        if ap3_sync_step 'sync receipt publication' ap3_sync_result ok "${2:-}"; then return 0; fi
        ap3_sync_result failed "${2:-}" || true
        echo "SYNC-MISMATCH: $AP3_SYNC_REASON"; return 1
      else
        ap3_sync_result failed "${2:-}" || true
        echo "SYNC-MISMATCH: $AP3_SYNC_REASON"
        echo 'ap3-sync done (failed)'; return 1
      fi ;;
    ap3-enable)
      # worker slots only (never main/merge/autoreview: one merge brain on khalidWorks); arg = number of prep slots (1-4)
      [[ "$2" =~ ^[1-4]$ ]] || { echo "usage: ap3-enable <1-4>"; return; }
      worker_runtime || return 1
      A3=/home/khalid/work/baloot-autopilot3; U=$HOME/.config/systemd/user; mkdir -p "$U"
      cp -f "$A3/units/baloot-autopilot-prep@.service" "$A3/units/baloot-governor.service" "$A3/units/baloot-governor.timer" "$U/"
      for i in $(seq 1 "$2"); do sed "s/prep1/prep$i/g; s/@1/@$i/g" "$A3/units/baloot-autopilot-prep1.timer" > "$U/baloot-autopilot-prep$i.timer"; done
      mkdir -p "$U/baloot-autopilot-prep@.service.d"
      printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/code_generation.py /home/khalid/work prep.sh %%i\nEnvironment=BALOOT2_SHADOW=0\nEnvironment=BALOOT_HOST=sknana\nEnvironment=BALOOT_BIN_DIR=%s\nEnvironment=PATH=%s:/usr/local/bin:/usr/bin:/bin\n' "$WORKER_BIN" "$WORKER_BIN" > "$U/baloot-autopilot-prep@.service.d/live.conf"
      mkdir -p "$U/baloot-governor.service.d"
      printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/code_generation.py /home/khalid/work governor.py\nEnvironment=BALOOT_HOST=sknana\n' > "$U/baloot-governor.service.d/landed.conf"
      systemctl --user daemon-reload
      systemctl --user enable --now baloot-governor.timer $(for i in $(seq 1 "$2"); do echo baloot-autopilot-prep$i.timer; done) 2>&1 | tail -2
      systemctl --user list-timers --no-legend 'baloot-*' | awk '{print $NF}' ;;
    ap3-disable)
      systemctl --user disable --now $(systemctl --user list-unit-files --no-legend 'baloot-*' | awk '/timer/{print $1}') 2>&1 | tail -2
      systemctl --user stop 'baloot-autopilot-prep@*.service' 2>&1 | tail -1; pkill -f '/home/khalid/work/codex-tasks/devtools/gate.py /home/khalid/work/baloot-autopilot3/baloot-runs/' ; echo disabled+stopped ;;
    ap3-stop)
      # stop ONE sknana worker slot run (systemd stops its whole cgroup; the timer stays enabled)
      [[ "$2" =~ ^[1-9]$ ]] || { echo "usage: ap3-stop <slot>"; return; }
      systemctl --user stop "baloot-autopilot-prep@$2.service" 2>&1 | tail -1; echo "stopped prep@$2" ;;
    ap3-run)
      # read-only: newest run dir of a sknana worker slot; tails its small logs (npm/pg/clone/conflict)
      [[ "$2" =~ ^[1-9]$ ]] || { echo "usage: ap3-run <slot>"; return; }
      r=$(ls -td /home/khalid/work/baloot-autopilot3/baloot-runs/prep$2.* 2>/dev/null | head -1); [ -n "$r" ] || { echo "no run dir"; return; }
      echo "RUN $r"; for f in clone.log npm-ci.log pg-init.log pg-migrate.log conflict.out.log; do [ -f "$r/$f" ] && { echo "== $f"; tail -n 15 "$r/$f" | cut -c1-240; }; done
      echo "== env"; command -v node npm gh codex git 2>&1 | head -5 ;;
    ap3-log) tail -n "${2:-40}" /home/khalid/work/baloot-autopilot3/baloot-log.txt 2>&1 | cut -c1-240 ;;
    push-ap2) bash "$d/claude-push-ap2.sh" 2>&1 | tail -3 ;;
    push-ap3) ( cd "$d/wt-port" && tar czf - --exclude=node_modules --exclude=__pycache__ --exclude=.git baloot-autopilot3 ) | $SSH $R "mkdir -p $d/review-ap2 && cat > $d/review-ap2/ap3.tgz && sha256sum $d/review-ap2/ap3.tgz" ;;   # Claude 2026-11-07: whole-Aqar-copy package
    sync-task)
      # Claude 2026-11-06 (owner «اخطائك متكرره»: 3 sknana tasks today lacked their input files): copy every
      # /home/khalid/work/codex-tasks/<relpath> named in the task file (and in the files it names, one level) from
      # khalidWorks, md5-verified; only regular paths inside codex-tasks; never '..'; reports MISSING ones.
      valid_task "$2" || { echo "bad task name"; return; }
      if ! ap3_safe_sync_destinations "$2.md.new" "$2.md"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      if ap3_coupled_tooling "$2.md" "$2.md.new"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      # Claude 2026-11-07: always refresh the task file from khalidWorks, md5-verified (an edited task was never re-copied).
      tf="$d/$2.md"; twant=$($SSH $R "md5sum $d/$2.md" | cut -d' ' -f1)
      [ -n "$twant" ] && $SCP "$R:$d/$2.md" "$tf.new" && [ "$(md5sum < "$tf.new" | cut -d' ' -f1)" = "$twant" ] && mv "$tf.new" "$tf" || { rm -f "$tf.new"; echo "task file missing or md5 mismatch: $2"; return; }
      echo "task-file $2 md5=$twant"
      refs=$(grep -oE "/home/khalid/work/codex-tasks/[A-Za-z0-9._/-]+" "$tf" | sed 's#^/home/khalid/work/codex-tasks/##; s#[.,;:)]*$##' | grep -v '\.\.' | sort -u)
      n=0; miss=0
      for r in $refs; do
        case "$r" in *-result.md|*-last.md|*-run.log|*-libadmit.md|*.patch|*/|wt-*) continue;; esac   # deliverables, not inputs
        case "$r" in "$2"/*) continue;; esac   # Claude 2026-11-07: the task's own output directory (draft-security-scans-r1/...) is a deliverable
        $SSH $R "test -d $d/$r" 2>/dev/null && continue                                              # directories
        if ! ap3_safe_sync_destinations "$r.new" "$r"; then
          echo "REFUSED: coupled tooling member requires ap3-sync bundle"
          return
        fi
        if ap3_coupled_tooling "$r" "$r.new"; then
          echo "COUPLED $r (delivered by ap3-sync)"
          continue
        fi
        if $SSH $R "test -f $d/$r" 2>/dev/null; then
          mkdir -p "$d/$(dirname "$r")"; want=$($SSH $R "md5sum $d/$r" | cut -d' ' -f1)
          $SCP "$R:$d/$r" "$d/$r.new" && [ "$(md5sum < "$d/$r.new" | cut -d' ' -f1)" = "$want" ] && mv "$d/$r.new" "$d/$r" && n=$((n+1)) || { echo "MISMATCH $r"; rm -f "$d/$r.new"; miss=$((miss+1)); }
        elif [ -e "$d/$r" ]; then echo "LOCAL-ONLY $r (exists on sknana)"
        else echo "MISSING $r"; miss=$((miss+1)); fi
      done
      echo "sync-task $2: synced=$n missing_or_bad=$miss"
      ;;
    sync-dcwatch)
      # copy ONLY sknana-tools/dc-watch.ps1 from khalidWorks to C:\Users\Public (backup kept)
      t=/mnt/c/Users/Public/dc-watch.ps1; cp "$t" "$t.bak-$(date -u +%H%M%S)" 2>/dev/null
      $SCP "$R:$d/sknana-tools/dc-watch.ps1" "$t.new" && mv "$t.new" "$t" && sha256sum "$t"
      ;;
    dc-out)
      echo "--- dc-launch.log"; tr -d '\r' < /mnt/c/Users/Public/dc-launch.log 2>/dev/null | tail -20
      date -u +%FT%TZ; ls -l --time-style=+%FT%T /mnt/c/Users/Public/restart-dc.* /mnt/c/Users/Public/dc-watch.ps1 2>&1
      echo "--- restart-dc.out"; tr -d '\r' < /mnt/c/Users/Public/restart-dc.out 2>&1 | head -40
      ;;
    restart-dc)
      # Claude 2026-11-06: interop from this systemd context is unreliable (vsock accept4 110), so only write a flag file;
      # the Windows scheduled task BalootDCWatch (C:\Users\Public\dc-watch.ps1, every minute) restarts Desktop Commander.
      f=/mnt/c/Users/Public/restart-dc.flag; o=/mnt/c/Users/Public/restart-dc.out
      before=$(stat -c %Y "$o" 2>/dev/null || echo 0); date -u +%FT%TZ > "$f" && echo "flag written $(date -u +%T)"
      # wait for the watcher's final 'end' (or ERROR) line, not just the first write (19:21Z run returned after 'start' only)
      for i in $(seq 1 50); do sleep 3; now=$(stat -c %Y "$o" 2>/dev/null || echo 0); [ "$now" -gt "$before" ] && grep -qE ' (end|ERROR)' "$o" 2>/dev/null && break; done
      [ "$now" -gt "$before" ] && tr -d '\r' < "$o" || echo "NO RESULT after 120s (is BalootDCWatch running? flag present: $([ -e "$f" ] && echo yes || echo no))"
      ;;
    sync-doc)
      case "$2" in BRIEF-CORE.md|claude-review-common.md|SUPERVISOR_RULES.md|SUPERVISOR_ROLE.md) ;; *) echo "REFUSED: doc not allowlisted"; return;; esac
      bk="$2.bak-$(date -u +%H%M%S)"
      if ! ap3_safe_sync_destinations "$2.new" "$bk" "$2"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      if ap3_coupled_tooling "$2" "$2.new" "$bk"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      cp "$d/$2" "$d/$bk" 2>/dev/null
      $SCP "$R:$d/$2" "$d/$2.new" && mv "$d/$2.new" "$d/$2" && sha256sum "$d/$2"
      ;;
    heavy-log)
      [[ "$2" =~ ^job-[0-9T]+-[0-9]+-[0-9]+$ ]] || { echo "bad job id"; return; }
      tail -c 5000 "/tmp/baloot-heavy-jobs/$2/output.log" 2>&1; echo; cat "/tmp/baloot-heavy-jobs/$2/receipt.json" 2>&1 | head -c 1500
      ;;
    queue) echo "--- sknana local feeder.queue"; cat "$d/feeder.queue" 2>/dev/null ;;
    dequeue)
      valid_task "$2" || { echo "bad task name"; return; }
      q="$d/feeder.queue"; [ -f "$q" ] || { echo "no local queue"; return; }
      if grep -qx "$2" "$q"; then grep -vx "$2" "$q" > "$q.tmp"; mv "$q.tmp" "$q"; echo "dequeued $2"; else echo "$2 not queued"; fi
      cat "$q"
      ;;
    install-relay-failover)
      # owner 2026-11-05 «نعم»: route sknana task traffic via khalidWorks relay (127.0.0.1:3128 there) over an ssh -L tunnel.
      u=$HOME/.config/systemd/user; mkdir -p $u
      printf '%s\n' '[Unit]' 'Description=Baloot tunnel to khalidWorks relay (127.0.0.1:3128)' '[Service]' \
        "ExecStart=/usr/bin/ssh -N -i $K -p 2222 -o BatchMode=yes -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:3128:127.0.0.1:3128 $R" \
        'Restart=always' 'RestartSec=10' '[Install]' 'WantedBy=default.target' > $u/baloot-relay-tunnel.service
      systemctl --user daemon-reload && systemctl --user enable --now baloot-relay-tunnel.service 2>&1
      sleep 4; echo "tunnel: $(systemctl --user is-active baloot-relay-tunnel.service)"
      echo "via relay: $(timeout 10 curl -sS -o /dev/null -w '%{http_code}' -x http://127.0.0.1:3128 https://api.github.com 2>&1)"
      c=/home/khalid/.local/bin/codex
      if ! grep -q 'baloot-relay-wrapper v2' "$c" 2>/dev/null; then
        grep -q 'baloot-relay-wrapper' "$c" 2>/dev/null || { [ -e "$c.real" ] || mv "$c" "$c.real"; }
        printf '%s\n' '#!/bin/bash' '# baloot-relay-wrapper v2 (exec -a keeps argv0=codex so heartbeat/seat counting still sees codex): use the khalidWorks relay when the tunnel answers (sknana direct internet is flaky)' \
          'if timeout 4 curl -s -o /dev/null -x http://127.0.0.1:3128 https://api.github.com; then' \
          '  export HTTPS_PROXY=http://127.0.0.1:3128 HTTP_PROXY=http://127.0.0.1:3128 https_proxy=http://127.0.0.1:3128 http_proxy=http://127.0.0.1:3128' \
          '  export NO_PROXY=localhost,127.0.0.1,192.168.100.100 no_proxy=localhost,127.0.0.1,192.168.100.100' \
          'fi' 'exec -a "$0" "$0.real" "$@"' > "$c" && chmod +x "$c"
      fi
      echo "wrapper: $(head -2 $c | tail -1)"; ls -l $c $c.real
      ;;
    sync-devtools)
      # copy ONE allowlisted devtools file from khalidWorks (exact names only), keep a backup
      case "$2" in post_packet.py|overlap-stacks.json|gate_slots.py|gate.py|gate_test_inputs.py|gate_import_refs.cjs|trailer-grandfathered.json|heavy_receipts.py|overlap-claim-paths.json|overlap-retired-claims.json|overlap-released-paths.json|overlapcheck.py|overlap_claim_paths.py|overlap_retirements.py) ;; *) echo "REFUSED: file not allowlisted"; return;; esac
      bk="devtools/$2.bak-$(date -u +%H%M%S)"
      if ! ap3_safe_sync_destinations "devtools/$2.new" "$bk" "devtools/$2"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      if ap3_coupled_tooling "devtools/$2" "devtools/$2.new" "$bk"; then
        echo "REFUSED: coupled tooling member requires ap3-sync bundle"
        return
      fi
      cp "$d/devtools/$2" "$d/$bk" 2>/dev/null
      $SCP "$R:$d/devtools/$2" "$d/devtools/$2.new" && mv "$d/devtools/$2.new" "$d/devtools/$2" && sha256sum "$d/devtools/$2"
      ;;
    *) echo "REFUSED: not in allowlist (status | tail <task> | kill-task <task> | win-procs | restart-dc | sync-task <task> | ping | sync-devtools <file> | install-relay-failover | queue | dequeue <task> | heavy-log <job-id> | sync-doc <file>)";;
  esac
}

self_update() {
  remote=$($SSH $R "sha256sum $d/sknana-tools/cmdlink.sh" 2>/dev/null | cut -d' ' -f1)
  [ -n "$remote" ] && [ "$remote" != "$(sha256sum "$0" | cut -d' ' -f1)" ] || return 0
  $SCP "$R:$d/sknana-tools/cmdlink.sh" "$0.new" && bash -n "$0.new" && mv "$0.new" "$0" && echo "$(date -u +%FT%TZ) self-updated to $remote" >> $log && exec 9>&- && exec /bin/bash "$0"
}
while :; do
  self_update
  ids=$($SSH $R "mkdir -p $RC; cd $RC && find . -maxdepth 1 -name '*.taking' -mmin +10 -exec sh -c 'mv \"\$1\" \"\${1%.taking}.cmd\"' _ {} \\; ; for f in *.cmd; do [ -e \"\$f\" ] || continue; id=\${f%.cmd}; mv \"\$f\" \"\$id.taking\" && echo \$id; done" 2>>$log)
  for id in $ids; do
    [[ "$id" =~ ^[A-Za-z0-9._-]+$ ]] || continue
    line=$($SSH $R "cat $RC/$id.taking" 2>>$log | head -1)
    echo "$(date -u +%FT%TZ) $id: $line" >> $log
    { echo "# sknana cmdlink $id: $line"; run_handler "$line"; } > "$d/cmd-out/$id.out" 2>&1
    # Consumers must never observe a partially uploaded sync result. Publish
    # the complete output with a same-directory rename before acknowledging it.
    $SCP "$d/cmd-out/$id.out" "$R:$RC/.$id.out.tmp" 2>>$log && $SSH $R "mv $RC/.$id.out.tmp $RC/$id.out && rm -f $RC/$id.taking" 2>>$log
  done
  # Claude 2026-11-07: ship the sknana worker-slot log to the one pilot on khalidWorks every ~60 s
  # Claude 2026-11-07: one pilot on two hosts — keep sknana's code (every ~5 min) and supervisor state (every ~60 s:
  # guidance/evidence/fixcount/focus, khalidWorks is authoritative) in step with khalidWorks automatically.
  n_ap3=$(( ${n_ap3:-0} + 1 ))
  if [ -d /home/khalid/work/baloot-autopilot3 ] && [ $((n_ap3 % 15)) = 0 ]; then run_handler "ap3-sync" >> $log 2>&1; fi
  # Claude 2026-11-07 (root fix): state written uses the shared atomic revision protocol.
  if [ -d /home/khalid/work/baloot-autopilot3/baloot-state ] && [ $((n_ap3 % 3)) = 1 ]; then
    AP3_SYNC_REASON=
    if ap3_state_decisions && ap3_sync_step 'sync receipt publication' ap3_sync_result ok >> "$log" 2>&1; then :
    else ap3_sync_result failed >> "$log" 2>&1 || true; fi
    ap3_sync_capacity >> "$log" 2>&1 || echo "$(date -u +%FT%TZ) capacity observation unavailable" >> "$log"
  fi
  if [ $((n_ap3 % 3)) = 0 ] && [ -f /home/khalid/work/baloot-autopilot3/baloot-log.txt ]; then
    ap3_remote "runtime-put sknana-log.txt" < /home/khalid/work/baloot-autopilot3/baloot-log.txt 2>>$log; fi
  # deep review 2026-11-08: the live-claim list is shipped EVERY iteration and replaced atomically (a lagging or half-written list let
  # khalidWorks treat a live sknana claim as stale and hand the PR to a second slot)
  if [ -d /home/khalid/work/baloot-autopilot3/baloot-state ]; then
    if python3 /home/khalid/work/baloot-autopilot3/sup/worker-heartbeat.py > /tmp/sknana-working.json; then
      ap3_remote "runtime-put sknana-working.json" < /tmp/sknana-working.json 2>>$log
    fi
  fi
  sleep 20
done
