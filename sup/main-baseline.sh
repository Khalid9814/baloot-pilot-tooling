#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# One clean-main gate supplies baseline exemptions. Only complete, validated setup
# can publish repository failures; infrastructure failures keep the last valid file.
# This is a non-database lane (owner lesson 111); gate.py supplies its build prerequisites.
set -uo pipefail
D=/home/khalid/work/baloot-autopilot3; S=$D/baloot-state; R=Khalid9814/baloot-platform; LOG=$D/baloot-log.txt
log() { echo "$(date -u +%FT%TZ) [baseline] $*" >> "$LOG"; }
exec 9> "$D/.main-baseline.lock"; flock -n 9 || exit 0
# A killed gate gets one retry on the existing timer, after shared-host pressure
# subsides. Keep this receipt across setup/lock deferrals and service exits.
read -r killed_head killed_attempts < <(python3 - "$S" <<'PY'
import json, sys
from pathlib import Path
root=Path(sys.argv[1]); retry=root/'main-baseline-retry.json'
try:
    row=json.loads((retry if retry.exists() else root/'main-baseline-last-attempt.json').read_text())
    count=row.get('killed_attempts', int(row.get('stage')=='gate' and row.get('rc')==137))
    if count and not retry.exists():
        # Adopt the pre-fix killed attempt before a later setup failure can
        # replace last-attempt.json. The baseline lock serializes this writer.
        import os
        row['killed_attempts']=count
        tmp=retry.with_suffix('.tmp');tmp.write_text(json.dumps(row));os.replace(tmp,retry)
    if count==1 and row.get('stage')=='gate' and row.get('rc')==137:
        (root/'ESCALATE-main-baseline').unlink(missing_ok=True)
    print(row.get('head') or '-', count)
except (OSError,ValueError,TypeError): print('-',0)
PY
)
retry_ready() {
  # Use the governor's validated atomic observation; stale/missing is not calm.
  PYTHONPATH="$D/sup" python3 - "$S/load-level" <<'PY'
import sys
from governor_snapshot import snapshot
try: ready=snapshot(sys.argv[1])['level']=='green'
except (OSError,ValueError,KeyError,TypeError): ready=False
raise SystemExit(0 if ready else 1)
PY
}
if [ "$killed_attempts" = 1 ] && ! retry_ready; then
  log "retry deferred: waiting for a fresh green governor observation"; exit 0
fi
# Reserve while idle; setup is bounded and capacity never owns the PR gate lock.
exec 7> "$D/.gate.lock"
if ! flock -n 7; then log "deferred: a PR gate holds the heavy-check lock"; exit 0; fi
W=$(mktemp -d "$D/baloot-runs/baseline.XXXXXXXX") || exit 1
stage=clone; sha=""; gate_rc=""; started=$(date -u +%FT%TZ); preserve_attempt=0
finish() {
  local result=$?
  trap - EXIT
  [ "$preserve_attempt" = 0 ] || exit "$result"
  # ESCALATE-* is already consumed by watchdog R8. This is detection only.
  python3 - "$S" "$W" "$stage" "$result" "$sha" "$started" "$gate_rc" "$killed_attempts" <<'PY'
import json, os, sys, time
from pathlib import Path
state,logs,stage,rc,head,started,gate_rc,killed_attempts=sys.argv[1:]
root=Path(state); rc=int(rc)
data=dict(stage=stage,rc=rc,head=head,logs=logs,started=started,finished=time.time(),gate_rc=gate_rc)
retry=root/'main-baseline-retry.json'
if stage=='gate' and rc==137:
    count=int(killed_attempts)+1
    data.update(killed_attempts=count,retry_pending=count==1)
    tmp=retry.with_suffix('.tmp');tmp.write_text(json.dumps(data));os.replace(tmp,retry)
path=root/'main-baseline-last-attempt.json';tmp=path.with_suffix('.tmp')
tmp.write_text(json.dumps(data));os.replace(tmp,path)
alert=root/'ESCALATE-main-baseline'
if data.get('retry_pending'):
    alert.unlink(missing_ok=True)
elif rc:
    # Lesson 353: only incomplete setup/execution escalates; validated main
    # failures are recorded in main-baseline.json and the known-failure registry.
    alert.write_text(f"baseline stage={stage} rc={rc} gate_rc={gate_rc}; diagnostics: {logs}; previous valid baseline retained on infrastructure failure\n")
else:
    alert.unlink(missing_ok=True)
PY
  log "attempt stage=$stage rc=$result gate_rc=${gate_rc:-none}; logs $W"
  exit "$result"
}
trap finish EXIT
# Setup cannot reserve the PR lock; recheck idle admission when it is ready.
flock -u 7
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
[ -z "${BALOOT_BIN_DIR:-}" ] || export PATH=$BALOOT_BIN_DIR:/usr/local/bin:/usr/bin:/bin
# Same tool resolution and governor setting as prep.sh/local_gate.
for _fr in "${FLUTTER_ROOT:-/nonexistent}" "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
  [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; export PATH="$_fr/bin:$_fr/bin/cache/dart-sdk/bin:$PATH"; break; }
done
setup_timeout=${PILOT_BASELINE_SETUP_TIMEOUT:-600}
capacity_timeout=${PILOT_BASELINE_CAPACITY_TIMEOUT:-600}
[[ "$setup_timeout" =~ ^[1-9][0-9]*$ && "$capacity_timeout" =~ ^[1-9][0-9]*$ ]] &&
  [ "$setup_timeout" -le 600 ] && [ "$capacity_timeout" -le 600 ] || exit 2
timeout -k 5 "$setup_timeout" gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate > "$W/clone.log" 2>&1 || { log "clone failed"; exit 1; }
cd "$W/repo" || exit 1
timeout -k 5 "$setup_timeout" git checkout -q --detach origin/main >> "$W/clone.log" 2>&1 || exit 1
sha=$(timeout -k 5 "$setup_timeout" git rev-parse HEAD) || exit 1
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 1
if [ "$sha" != "$killed_head" ]; then
  killed_attempts=0
elif [ "$killed_attempts" -ge 2 ]; then
  log "gate deferred: retry exhausted for ${sha:0:12}; escalation retained"
  preserve_attempt=1; exit 0
fi
stage=npm-root
timeout -k 5 "$setup_timeout" bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || { log "npm (root) failed"; exit 1; }
stage=npm-api
timeout -k 5 "$setup_timeout" bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || { log "npm (api) failed"; exit 1; }
export VITEST_MAX_WORKERS=$(bash -c '. "$1" 2>/dev/null; echo "${VITEST_WORKERS:-4}"' _ "$S/load-level" 2>/dev/null || echo 4)
export BALOOT_GATE_BASELINE_OUT="$W/baseline.json"
stage=gate
if [ "$killed_attempts" = 1 ] && ! retry_ready; then
  log "retry deferred: governor capacity changed during setup"; preserve_attempt=1; exit 0
fi
flock -n 7 || { log "gate deferred: a PR started during setup"; exit 0; }
# Bound the actual gate group, including TERM-resistant children. The outer
# slot-wait guard must allow the runner's 30-second shutdown before forcing KILL.
# The waiting shell preserves 137 when timeout kills its own process group;
# otherwise the Python slot runner converts child.wait() == -9 into exit 247.
nice -n 10 timeout --verbose -k 45 3660 /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- \
  bash -c 'timeout --verbose -k 5 3600 "$@"; result=$?; exit "$result"' baseline-gate \
  /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$W/repo" --base origin/main --baseline > "$W/gate.log" 2>&1
gate_rc=$?
flock -u 7; exec 7>&-
case "$gate_rc" in 0|1) ;; *) log "gate incomplete rc=$gate_rc; previous baseline kept"; exit "$gate_rc" ;; esac
stage=publish
# gate.py marks setup valid only after successful prerequisites and unchanged input.
python3 - "$W/baseline.json" "$S" "$sha" <<'PY'
import json, os, sys
from pathlib import Path
source,state,head=sys.argv[1:];data=json.loads(Path(source).read_text())
steps=data.get('steps')
if (data.get('main_sha')!=head or data.get('setup_valid') is not True or data.get('complete') is not True or
    not isinstance(steps,dict) or not steps or any(type(v) not in (int,type(None)) for v in steps.values())):
    raise ValueError('incomplete baseline or invalid setup/input identity')
root=Path(state);dest=root/'main-baseline.json';tmp=dest.with_suffix('.tmp')
tmp.write_text(json.dumps(data));os.replace(tmp,dest)
(root/'main-baseline-failing.txt').write_text(''.join(k+'\n' for k,v in steps.items() if v not in (0,None)))
PY
if [ "$?" != 0 ]; then log "baseline refused: invalid or incomplete result; previous baseline kept"; exit 1; fi
rm -f "$S/main-baseline-retry.json"
log "main baseline on ${sha:0:8}: gate rc=$gate_rc, $(grep -c . "$S/main-baseline-failing.txt") step(s) failing on main"
# Owner DAILY-POLISH F2: exact failing test names from this validated clean-main run.
_mk=$(/usr/bin/python3 "$D/sup/main-known-auto.py" "$sha" "$S/main-known-failures.auto.txt" "$W/gate.log" "$W"/gate-*-logs/*.log 2>&1) \
  && log "auto main-known registry: $_mk" || log "auto main-known registry NOT written: ${_mk:0:200}"
stage=capacity
exec 6> "$D/.baseline-capacity.lock"
flock -n 6 || { log "capacity deferred: measurement already running"; exit 0; }
exec 7> "$D/.gate.lock"
flock -n 7 || { log "capacity deferred: a PR gate is running"; exit 0; }
flock -u 7; exec 7>&-
timeout -k 5 "$capacity_timeout" bash "$D/sup/capacity.sh" "$W/repo" "$sha" > "$W/capacity.log" 2>&1 || { log "capacity measurement failed"; exit 1; }
stage=done
exit 0
