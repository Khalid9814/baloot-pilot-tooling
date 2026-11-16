#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Baloot port (one pilot, two hosts), runs ON khalidWorks: atomic PR claim shared by every slot on both hosts.
# Usage: claim.sh claim <pr> <host> <pid> | claim.sh release <pr> [<host> <pid>]
# Deep review 2026-11-08: (1) claim and release are serialized by a mutex (two slots could both judge a lock stale, and one
# deleted the other's fresh lock -> double claim); (2) a sknana holder is stale only when sknana's FRESH working list omits the PR
# for 10+ min; missing/stale observation never establishes death;
# (3) an identity-free release cannot remove any live claim, on either host.
set -u
S=${BALOOT_STATE:-/home/khalid/work/baloot-autopilot3/baloot-state}
op=${1:?op}; pr=${2:?pr}
[[ "$pr" =~ ^[0-9]+$ ]] || exit 2
L="$S/claimlock-$pr"
exec 7>"$S/.claimlock.mutex"
# Admission is a capacity probe. An active publisher owns this mutex until
# mutation completes; a competing claim must defer without waiting on it.
if [ "$op" = claim ] || [ "$op" = claim-repair-v1 ] || [ "$op" = claim-task-repair-v2 ] || [ "$op" = adopt-accounting ] || [ "$op" = credit-rounds ]; then flock -n 7 || exit 1
else flock -w 30 7 || exit 1; fi
stale() {
  python3 - "$S" "$pr" "$(dirname "$0")" <<'DEAD'
import sys
sys.path.insert(0,sys.argv[3])
from claim_identity import retire_dead
from task_close.capability import guard_reclaim_locked
guard_reclaim_locked(sys.argv[1],int(sys.argv[2]))
sys.exit(0 if retire_dead(sys.argv[1],int(sys.argv[2])) else 1)
DEAD
}

local_identity() {
  python3 - "$1" "$2" "$L/identity.json" <<'IDENTITY'
import json, math, sys
from pathlib import Path
import psutil
op,pid,path=sys.argv[1],int(sys.argv[2]),Path(sys.argv[3])
try:
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    current=dict(pid=pid,boot=boot,created=psutil.Process(pid).create_time())
    if op=='save':
        path.write_text(json.dumps(current)+'\n')
        if json.loads(path.read_text())!=current:raise ValueError('identity persistence failed')
        sys.exit(0)
    # Legacy records can only be retired on positive process absence. A live
    # PID without an original start identity is unresolved, never guessed dead.
    if not path.exists():sys.exit(1)
    saved=json.loads(path.read_text())
    if (set(saved)!={'pid','boot','created'} or saved['pid']!=pid or
        not isinstance(saved['boot'],str) or not saved['boot'] or
        type(saved['created']) not in (int,float) or not math.isfinite(saved['created'])):
        raise ValueError('malformed process identity')
    sys.exit(0 if saved!=current else 1)
except psutil.NoSuchProcess:
    sys.exit(0 if op=='stale' else 1)
except (OSError,ValueError,TypeError,psutil.Error) as exc:
    print('claim process identity unavailable: '+str(exc),file=sys.stderr)
    sys.exit(1)
IDENTITY
}
case "$op" in
  claim|claim-repair-v1|claim-task-repair-v2|adopt-accounting|credit-rounds)
    host=${3:?host}; pid=${4:?pid}
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] && [[ "$host" = khalidWorks || "$host" = sknana ]] || exit 2
    { [ "$op" = claim ] || [ "$op" = claim-repair-v1 ] || [ "$op" = claim-task-repair-v2 ]; } || [ "$host" = khalidWorks ] || exit 2
    if [ "$op" = claim ] || [ "$op" = claim-repair-v1 ] || [ "$op" = claim-task-repair-v2 ]; then
    python3 - "$S" "$pr" "$(dirname "$0")" "$op" <<'CHECK' || exit 1
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked,load
from task_close.capability import admit_locked
admit_locked(sys.argv[1],int(sys.argv[2]),sys.argv[4])
if sys.argv[4]=='claim' and 'rounds' in load(sys.argv[1],int(sys.argv[2])):
    raise ValueError('repair accounting protocol upgrade required; legacy worker cannot claim adopted PR')
apply_locked(sys.argv[1],int(sys.argv[2]),'check')
CHECK
    fi
    if mkdir "$L" 2>/dev/null || { stale && rm -rf "$L" && mkdir "$L" 2>/dev/null; }; then
      python3 - "$L" "$host" "$pid" "${5:-}" "${6:-}" <<'LEASE' || { rm -rf "$L"; exit 1; }
import json,sys,time,uuid,math
from pathlib import Path
root,host,pid,boot,created=sys.argv[1:];root=Path(root)
(root/'generation').write_text(uuid.uuid4().hex+'\n')
if host=='sknana':
    if not boot or not created or not math.isfinite(float(created)) or float(created)<=0:raise ValueError('remote process start identity required')
    (root/'identity.json').write_text(json.dumps(dict(pid=int(pid),boot=boot,created=float(created),observed=time.time())))
LEASE
      _purpose=repair; { [ "$op" = claim ] || [ "$op" = claim-repair-v1 ] || [ "$op" = claim-task-repair-v2 ]; } || _purpose=$op
      if printf '%s\n' "$_purpose" > "$L/purpose" && printf '%s %s\n' "$host" "$pid" > "$L/holder" &&
          [ "$(cat "$L/holder")" = "$host $pid" ] &&
          { [ "$host" != khalidWorks ] || local_identity save "$pid"; } &&
          { { [ "$op" != claim ] && [ "$op" != claim-repair-v1 ] && [ "$op" != claim-task-repair-v2 ]; } || { date +%s > "$S/lastclaim-$pr.tmp" && mv "$S/lastclaim-$pr.tmp" "$S/lastclaim-$pr"; }; }; then
        if [ "$op" = claim-repair-v1 ] || [ "$op" = claim-task-repair-v2 ]; then
          python3 - "$S" "$pr" "$(dirname "$0")" "$host" "$pid" "$(cat "$L/generation")" "$op" <<'PROTOCOL' || { rm -rf -- "$L"; exit 1; }
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[3])
from repair_lifecycle.records import REPAIR_PROTOCOL,lease_identity
from pr_lifecycle import save
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
lease=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))
save(Path(state)/f'claimlock-{pr}'/'repair-protocol.json',dict(protocol=REPAIR_PROTOCOL,lease=lease),durable=True)
if sys.argv[7]=='claim-task-repair-v2':
    from task_close.capability import issue_locked
    issue_locked(state,pr,dict(host=host,pid=pid,generation=generation))
PROTOCOL
        fi
        cat "$L/generation"; exit 0
      fi
      # Still under the mutex: this is precisely the reservation we created.
      rm -rf -- "$L"; exit 1
    fi
    exit 1 ;;
  check)
    host=${3:?host}; pid=${4:?pid}; generation=${5:?generation}
    [ "$(cat "$L/holder" 2>/dev/null)" = "$host $pid" ] && [ "$(cat "$L/generation" 2>/dev/null)" = "$generation" ] || exit 1
    [ "$(cat "$L/purpose" 2>/dev/null || echo repair)" = repair ] || exit 1
    python3 - "$S" "$pr" "$(dirname "$0")" "$host" "$pid" "$generation" <<'FENCE'
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked
apply_locked(sys.argv[1],int(sys.argv[2]),'check',lease=dict(host=sys.argv[4],pid=int(sys.argv[5]),generation=sys.argv[6]))
FENCE
    exit $? ;;
  # Supervisor 2026-11-07 (root fix, #1558 double claim): a release only removes the lock its OWN holder took.
  release)
    host=${3:-}; pid=${4:-}; generation=${5:-}
    [ -d "$L" ] || exit 0
    read -r h p < "$L/holder" 2>/dev/null || true
    if [ -n "$host" ] && [ -n "$pid" ]; then
      [ "${h:-} ${p:-}" = "$host $pid" ] || exit 0
      [ -n "$generation" ] && [ "$(cat "$L/generation" 2>/dev/null)" = "$generation" ] || exit 0
    elif ! stale; then
      exit 0
    fi
    python3 - "$S" "$pr" "$(dirname "$0")" <<'TASKRELEASE' || exit 1
import sys
sys.path.insert(0,sys.argv[3])
from task_close.capability import release_locked
release_locked(sys.argv[1],int(sys.argv[2]))
TASKRELEASE
    rm -rf "$L"; exit 0 ;;
  *) exit 2 ;;
esac
