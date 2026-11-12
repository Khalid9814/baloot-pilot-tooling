#!/bin/bash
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
exec 7>"$S/.claimlock.mutex"; flock -w 30 7 || exit 1
stale() {
  [ -d "$L" ] || return 1
  read -r h p < "$L/holder" 2>/dev/null || { [ -n "$(find "$L" -maxdepth 0 -mmin +3)" ]; return; }
  if [ "$h" = khalidWorks ]; then
    local_identity stale "$p"; return
  fi
  if [ -n "$(find "$S/sknana-working.txt" -mmin -3 2>/dev/null)" ]; then
    grep -qx "$pr" "$S/sknana-working.txt" && return 1
    [ -n "$(find "$L" -maxdepth 0 -mmin +10)" ]; return
  fi
  echo "claim #$pr retained: remote liveness observation missing or stale" >&2
  return 1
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
  claim)
    host=${3:?host}; pid=${4:?pid}
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] && [[ "$host" = khalidWorks || "$host" = sknana ]] || exit 2
    if mkdir "$L" 2>/dev/null || { stale && rm -rf "$L" && mkdir "$L" 2>/dev/null; }; then
      if printf '%s %s\n' "$host" "$pid" > "$L/holder" &&
          [ "$(cat "$L/holder")" = "$host $pid" ] &&
          { [ "$host" != khalidWorks ] || local_identity save "$pid"; } &&
          date +%s > "$S/lastclaim-$pr.tmp" && mv "$S/lastclaim-$pr.tmp" "$S/lastclaim-$pr"; then
        exit 0
      fi
      # Still under the mutex: this is precisely the reservation we created.
      rm -rf -- "$L"; exit 1
    fi
    exit 1 ;;
  # Supervisor 2026-11-07 (root fix, #1558 double claim): a release only removes the lock its OWN holder took.
  release)
    host=${3:-}; pid=${4:-}
    [ -d "$L" ] || exit 0
    read -r h p < "$L/holder" 2>/dev/null || true
    if [ -n "$host" ] && [ -n "$pid" ]; then
      [ "${h:-} ${p:-}" = "$host $pid" ] || exit 0
    elif ! stale; then
      exit 0
    fi
    rm -rf "$L"; exit 0 ;;
  *) exit 2 ;;
esac
