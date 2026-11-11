#!/bin/bash
# Baloot port (one pilot, two hosts), runs ON khalidWorks: atomic PR claim shared by every slot on both hosts.
# Usage: claim.sh claim <pr> <host> <pid> | claim.sh release <pr> [<host> <pid>]
# Deep review 2026-11-08: (1) claim and release are serialized by a mutex (two slots could both judge a lock stale, and one
# deleted the other's fresh lock -> double claim); (2) a sknana holder is stale only when sknana's FRESH working list omits the PR
# for 10+ min, or after 150 min (longest run) when sknana's list is not arriving (sync lag must not free a live claim);
# (3) a release without the holder identity cannot remove a live sknana claim.
set -u
S=${BALOOT_STATE:-/home/khalid/work/baloot-autopilot3/baloot-state}
op=${1:?op}; pr=${2:?pr}
[[ "$pr" =~ ^[0-9]+$ ]] || exit 2
L="$S/claimlock-$pr"
exec 7>"$S/.claimlock.mutex"; flock -w 30 7 || exit 1
stale() {
  [ -d "$L" ] || return 1
  read -r h p < "$L/holder" 2>/dev/null || { [ -n "$(find "$L" -maxdepth 0 -mmin +3)" ]; return; }
  if [ "$h" = khalidWorks ]; then ! kill -0 "$p" 2>/dev/null; return; fi
  if [ -n "$(find "$S/sknana-working.txt" -mmin -3 2>/dev/null)" ]; then
    grep -qx "$pr" "$S/sknana-working.txt" && return 1
    [ -n "$(find "$L" -maxdepth 0 -mmin +10)" ]; return
  fi
  [ -n "$(find "$L" -maxdepth 0 -mmin +150)" ]
}
case "$op" in
  claim)
    host=${3:?host}; pid=${4:?pid}
    if mkdir "$L" 2>/dev/null || { stale && rm -rf "$L" && mkdir "$L" 2>/dev/null; }; then echo "$host $pid" > "$L/holder"; date +%s > "$S/lastclaim-$pr.tmp" && mv "$S/lastclaim-$pr.tmp" "$S/lastclaim-$pr"; exit 0; fi
    exit 1 ;;
  # Supervisor 2026-11-07 (root fix, #1558 double claim): a release only removes the lock its OWN holder took.
  release)
    host=${3:-}; pid=${4:-}
    [ -d "$L" ] || exit 0
    read -r h p < "$L/holder" 2>/dev/null || true
    if [ -n "$host" ] && [ -n "$pid" ]; then
      [ "${h:-} ${p:-}" = "$host $pid" ] || exit 0
    elif [ "${h:-}" = sknana ] && ! stale; then
      exit 0
    fi
    rm -rf "$L"; exit 0 ;;
  *) exit 2 ;;
esac
