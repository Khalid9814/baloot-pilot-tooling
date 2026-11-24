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
op=${1:?op}
pr=${2:?pr}
[[ "$pr" =~ ^[0-9]+$ ]] || exit 2
L="$S/claimlock-$pr"
_claim_sup=$(dirname "$0")
OP_PROFILE=
case "$op" in
  claim)
    OP_PROFILE='repair 1 legacy claim'
    ;;
  claim-repair-v1)
    OP_PROFILE='repair 1 repair claim'
    ;;
  claim-repair-leased-v1)
    OP_PROFILE='repair leased repair claim'
    ;;
  adopt-accounting)
    OP_PROFILE='adopt-accounting 0 none claim'
    ;;
  credit-rounds)
    OP_PROFILE='credit-rounds 0 none claim'
    ;;
  check)
    OP_PROFILE='repair 0 none check'
    ;;
  renew)
    OP_PROFILE='repair 0 none renew'
    ;;
  release)
    OP_PROFILE='release 0 none release'
    ;;
  *) exit 2 ;;
esac
read -r OP_PURPOSE OP_LASTCLAIM OP_PROTOCOL OP_KIND <<< "$OP_PROFILE"
if [ "$OP_KIND" = claim ] && [ "$OP_PURPOSE" != repair ] && [ "${3:-}" != khalidWorks ]; then
  exit 2
fi
if [ "$OP_KIND" = renew ]; then
  host=${3:?host}
  pid=${4:?pid}
  generation=${5:?generation}
fi
exec 7>"$S/.claimlock.mutex"
# Admission is a capacity probe. An active publisher owns this mutex until
# mutation completes; a competing claim must defer without waiting on it.
if [ "$OP_KIND" = claim ]; then
    flock -n 7 || exit 1
else
    flock -w 30 7 || exit 1
fi
stale() {
  python3 - "$S" "$pr" "$(dirname "$0")" <<'DEAD'
import sys
sys.path.insert(0,sys.argv[3])
from claim_identity import retire_dead
sys.exit(0 if retire_dead(sys.argv[1],int(sys.argv[2])) else 1)
DEAD
}

local_identity() {
  python3 - "$1" "$2" "$(dirname "$0")" "$L/identity.json" <<'IDENTITY'
import json, math, sys
from pathlib import Path
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import save
import psutil
op,pid,path=sys.argv[1],int(sys.argv[2]),Path(sys.argv[4])
try:
    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    current=dict(pid=pid,boot=boot,created=psutil.Process(pid).create_time())
    if op=='save':
        save(path,current,durable=True)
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
if [ "$OP_KIND" != check ] && [ "$OP_KIND" != renew ]; then
  if ! python3 - "$S" "$pr" "$(dirname "$0")" <<'PUBLICATION'
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import publication_retired
if not publication_retired(sys.argv[1], int(sys.argv[2])):
    raise SystemExit(1)
PUBLICATION
  then
    echo 'active publication custody' >&2
    exit 1
  fi
fi
if [ "$OP_KIND" = renew ]; then
  python3 - "$S" "$pr" "$host" "$generation" "$_claim_sup" <<'PUBLICATION_RENEW'
import json
import sys
from pathlib import Path

import psutil

state = Path(sys.argv[1])
pr = int(sys.argv[2])
host = sys.argv[3]
generation = sys.argv[4]
path = state / f"publication-{pr}.json"
if path.exists():
    record = json.loads(path.read_text())
    if not isinstance(record, dict):
        raise SystemExit("publication custody mismatch")
    identity = record.get("identity")
    if (
        record.get("host") != host
        or record.get("generation") != generation
        or not isinstance(identity, dict)
        or set(identity) != {"pid", "boot", "created", "observed"}
        or type(identity.get("pid")) is not int
        or not isinstance(identity.get("boot"), str)
        or type(identity.get("created")) not in (int, float)
    ):
        raise SystemExit("publication custody mismatch")
    if host == "sknana":
        sys.path.insert(0, sys.argv[5])
        from pr_lifecycle import remote_dead

        snapshot = json.loads((state / "sknana-working.json").read_text())
        if remote_dead(snapshot, identity):
            raise SystemExit("publication process is not live")
    else:
        current_boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if identity["boot"] != current_boot:
            raise SystemExit("publication custody host mismatch")
        try:
            process = psutil.Process(identity["pid"])
            if process.create_time() != identity["created"]:
                raise SystemExit("publication custody identity mismatch")
        except psutil.Error as error:
            raise SystemExit("publication process is not live") from error
PUBLICATION_RENEW
  [ "$?" = 0 ] || exit 1
fi
case "$OP_KIND" in
  claim)
    host=${3:?host}; pid=${4:?pid}
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] && [[ "$host" = khalidWorks || "$host" = sknana ]] || exit 2
    if [ "$OP_PURPOSE" != repair ] && [ "$host" != khalidWorks ]; then
      exit 2
    fi
    if [ "$OP_PROTOCOL" != none ]; then
    python3 - "$S" "$pr" "$(dirname "$0")" "$op" <<'CHECK' || exit 1
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked,load
if sys.argv[4]=='claim' and 'rounds' in load(sys.argv[1],int(sys.argv[2])):
    raise ValueError('repair accounting protocol upgrade required; legacy worker cannot claim adopted PR')
apply_locked(sys.argv[1],int(sys.argv[2]),'check')
CHECK
    fi
    if mkdir "$L" 2>/dev/null || { stale && rm -rf "$L" && mkdir "$L" 2>/dev/null; }; then
      python3 - "$L" "$host" "$pid" "${5:-}" "${6:-}" "$(dirname "$0")" <<'LEASE' || { rm -rf "$L"; exit 1; }
import json,sys,time,uuid,math
from pathlib import Path
sys.path.insert(0,sys.argv[6])
from pr_lifecycle import save
root,host,pid,boot,created=sys.argv[1:6];root=Path(root)
save(root/'generation',uuid.uuid4().hex+'\n',text=True,durable=True)
if host=='sknana':
    if not boot or not created or not math.isfinite(float(created)) or float(created)<=0:raise ValueError('remote process start identity required')
    save(root/'identity.json',dict(pid=int(pid),boot=boot,created=float(created),observed=time.time()),durable=True)
LEASE
      _purpose=$OP_PURPOSE
      if printf '%s\n' "$_purpose" > "$L/purpose" && printf '%s %s\n' "$host" "$pid" > "$L/holder" &&
          [ "$(cat "$L/holder")" = "$host $pid" ] &&
          { [ "$host" != khalidWorks ] || local_identity save "$pid"; }; then
        if [ "$OP_PROTOCOL" = repair ]; then
          python3 - "$S" "$pr" "$(dirname "$0")" "$host" "$pid" "$(cat "$L/generation")" <<'PROTOCOL' || { rm -rf -- "$L"; exit 1; }
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[3])
from repair_lifecycle.records import REPAIR_PROTOCOL,lease_identity
from pr_lifecycle import save
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
lease=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))
save(Path(state)/f'claimlock-{pr}'/'repair-protocol.json',dict(protocol=REPAIR_PROTOCOL,lease=lease),durable=True)
PROTOCOL
        fi
        if [ "$OP_LASTCLAIM" = leased ]; then
          if ! generation=$(cat "$L/generation"); then
            rm -rf -- "$L"
            exit 1
          fi
          python3 - "$S" "$pr" "$_claim_sup" "$host" "$pid" "$generation" <<'LEASE_ACQUIRE'
import json,sys
sys.path.insert(0,sys.argv[3])
import claim_snapshot
claim_snapshot.LEASE_MAX_NS=7200*1_000_000_000
from repair_lifecycle.records import lease_identity
from pr_lifecycle import save
from pathlib import Path
import time
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
ident=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))['identity']
holder=dict(host=host,pid=pid,boot_id=ident['boot'],start_time=ident['created'],claim_generation=generation)
result=claim_snapshot.acquire_locked(state,pr,holder)
try:
    save(Path(state)/f'lastclaim-{pr}',str(int(time.time()))+'\n',text=True,durable=True)
except BaseException:
    claim_snapshot.release_locked(state,pr,holder,result['token'])
    raise
print(json.dumps(dict(holder=holder,token=result['token']),separators=(',',':')))
LEASE_ACQUIRE
          acquire_status=$?
          if [ "$acquire_status" != 0 ]; then
            rm -rf -- "$L"
            exit 1
          fi
          exit 0
        fi
        if [ "$OP_LASTCLAIM" = 1 ]; then
          if ! date +%s > "$S/lastclaim-$pr.tmp"; then
            rm -rf -- "$L"
            exit 1
          fi
          if ! mv "$S/lastclaim-$pr.tmp" "$S/lastclaim-$pr"; then
            rm -rf -- "$L"
            exit 1
          fi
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
    lease_token=""
    [ "${6:-}" != lease ] || lease_token=$(cat)
    python3 - "$S" "$pr" "$(dirname "$0")" "$host" "$pid" "$generation" <<'FENCE' || exit 1
import sys
sys.path.insert(0,sys.argv[3])
from pr_lifecycle import apply_locked
apply_locked(sys.argv[1],int(sys.argv[2]),'check',lease=dict(host=sys.argv[4],pid=int(sys.argv[5]),generation=sys.argv[6]))
FENCE
    if [ "${6:-}" = lease ]; then
      CHECK_ARGS=(- "$S" "$pr" "$(dirname "$0")" "$host" "$pid" "$generation")
      CLAIM_TOKEN="$lease_token" python3 "${CHECK_ARGS[@]}" <<'LEASE_CHECK' || exit 1
import os,sys
sys.path.insert(0,sys.argv[3])
import claim_snapshot
from repair_lifecycle.records import lease_identity
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
ident=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))['identity']
holder=dict(host=host,pid=pid,boot_id=ident['boot'],start_time=ident['created'],claim_generation=generation)
claim_snapshot.validate_locked(state,pr,holder,os.environ.get('CLAIM_TOKEN',''))
LEASE_CHECK
    fi
    exit 0 ;;
  renew)
    [ "$(cat "$L/holder" 2>/dev/null)" = "$host $pid" ] || exit 1
    [ "$(cat "$L/generation" 2>/dev/null)" = "$generation" ] || exit 1
    [ "$(cat "$L/purpose" 2>/dev/null || echo repair)" = repair ] || exit 1
    lease_token=$(cat) || exit 1
    CLAIM_TOKEN="$lease_token" python3 - "$S" "$pr" "$_claim_sup" "$host" "$pid" "$generation" <<'LEASE_RENEW' || exit 1
import os,sys
sys.path.insert(0,sys.argv[3])
import claim_snapshot
claim_snapshot.LEASE_MAX_NS=7200*1_000_000_000
from repair_lifecycle.records import lease_identity
from pr_lifecycle import apply_locked
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
ident=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))['identity']
holder=dict(host=host,pid=pid,boot_id=ident['boot'],start_time=ident['created'],claim_generation=generation)
apply_locked(state,pr,'check',lease=dict(host=host,pid=int(pid),generation=generation))
claim_snapshot.renew_locked(state,pr,holder,os.environ.get('CLAIM_TOKEN',''))
LEASE_RENEW
    exit 0 ;;
  # Supervisor 2026-11-07 (root fix, #1558 double claim): a release only removes the lock its OWN holder took.
  release)
    host=${3:-}; pid=${4:-}; generation=${5:-}
    [ -d "$L" ] || exit 0
    read -r h p < "$L/holder" 2>/dev/null || true
    if [ -n "$host" ] && [ -n "$pid" ]; then
      [ "${h:-} ${p:-}" = "$host $pid" ] || exit 0
      [ -n "$generation" ] && [ "$(cat "$L/generation" 2>/dev/null)" = "$generation" ] || exit 0
      if [ "${6:-}" = lease ]; then
        lease_token=$(cat)
        CLAIM_TOKEN="$lease_token" python3 - "$S" "$pr" "$_claim_sup" "$host" "$pid" "$generation" <<'LEASE_RELEASE'
import os,sys
sys.path.insert(0,sys.argv[3])
import claim_snapshot
from repair_lifecycle.records import lease_identity
state,pr,host,pid,generation=sys.argv[1],int(sys.argv[2]),sys.argv[4],int(sys.argv[5]),sys.argv[6]
ident=lease_identity(state,pr,dict(host=host,pid=pid,generation=generation))['identity']
holder=dict(host=host,pid=pid,boot_id=ident['boot'],start_time=ident['created'],claim_generation=generation)
claim_snapshot.release_locked(state,pr,holder,os.environ.get('CLAIM_TOKEN',''))
LEASE_RELEASE
        release_status=$?
        if [ "$release_status" != 0 ]; then
          exit 1
        fi
      fi
    elif ! stale; then
      exit 0
    fi
    rm -rf "$L"; exit 0 ;;
  *) exit 2 ;;
esac
