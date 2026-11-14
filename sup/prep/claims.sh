lifecycle() { # Authoritative host; each operation takes the central claim mutex.
  local op=$1 pr=$2 sig=${3:-}
  # Ask only after the incident bytes have been published by the stop path.
  if [ "$op" = ask-continue ]; then
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      $KW_SSH "python3 '${KW_S%/baloot-state}/sup/owner_continuation.py' '$KW_S' '$pr'"
    else python3 "$D/sup/owner_continuation.py" "$S" "$pr"; fi
    return
  fi
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "python3 '${KW_S%/baloot-state}/sup/pr_lifecycle.py' '$KW_S' '$pr' '$op' '$sig' sknana '$$' '${CLAIM_GENERATION:-}'"
  else python3 "$D/sup/pr_lifecycle.py" "$S" "$pr" "$op" "$sig" khalidWorks $$ "${CLAIM_GENERATION:-}"; fi
}
lease_publish() { # Execute the mutation while the central claim mutex stays held.
  local pr=${fixpr:-${adopt:-}}
  if [ -z "$pr" ]; then "$@"; return; fi
  if [ "$1" = gh ]; then shift; set -- bash -c 'gh "$@"' _ "$@"; fi
  local -a args=(--state "$S" --pr "$pr" --host "${BALOOT_HOST:-khalidWorks}" --pid $$ --generation "${CLAIM_GENERATION:-}")
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then args=(--state "$KW_S" --pr "$pr" --host sknana --pid $$ --generation "${CLAIM_GENERATION:-}" --ssh "$KW_SSH"); fi
  local expected_head=""
  if [ "$1" = git ] && [ "${2:-}" = push ] && [ -n "${br:-}" ]; then expected_head=$(git rev-parse "origin/$br") || return 1
  elif [ -d "${W:-/nonexistent}/repo" ]; then expected_head=$(git -C "$W/repo" rev-parse HEAD) || return 1; fi
  [ -z "$expected_head" ] || args+=(--expected-head "$expected_head")
  if [ "$1" = git ] && [ "${2:-}" = push ]; then args+=(--result-head "$(git rev-parse HEAD)"); fi
  python3 "$D/sup/lease-publish.py" "${args[@]}" -- "$@"
}
claim_fence() {
  local pr=${1:-${fixpr:-${adopt:-}}}
  [ -n "$pr" ] || return 0
  [ -n "${CLAIM_GENERATION:-}" ] || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' check '$pr' sknana '$$' '$CLAIM_GENERATION'"
  else bash "$D/sup/claim.sh" check "$pr" khalidWorks $$ "$CLAIM_GENERATION"; fi
}
claim_pr() {
  local boot created
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    boot=$(cat /proc/sys/kernel/random/boot_id) || return 1
    created=$(python3 -c 'import psutil,sys;print(psutil.Process(int(sys.argv[1])).create_time())' $$) || return 1
    CLAIM_GENERATION=$($KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' claim '$1' sknana '$$' '$boot' '$created'") || return 1
  else CLAIM_GENERATION=$(bash "$D/sup/claim.sh" claim "$1" khalidWorks $$) || return 1; fi
  [[ "$CLAIM_GENERATION" =~ ^[0-9a-f]{32}$ ]]
}
release_pr() { [ -n "${1:-}" ] || return 0; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' release $1 sknana $$ ${CLAIM_GENERATION:-}" 2>/dev/null; else bash "$D/sup/claim.sh" release "$1" khalidWorks $$ "${CLAIM_GENERATION:-}"; fi; true; }

refresh_claim_state() { # Never start a remote writer from partial/failed state reads.
  local snapshot rc
  snapshot=$(mktemp "$S/.claim-snapshot-$1.XXXXXX") || return 1
  if ! $KW_SSH "python3 - '$KW_S' '$1'" > "$snapshot" <<'PYSNAPSHOT'
import base64, fcntl, hashlib, json, sys
from pathlib import Path
root, pr = Path(sys.argv[1]), sys.argv[2]
def scan():
    names = [f"evidence-{pr}.md", f"evidence-{pr}.md.identity.json", f"pending-squash-{pr}.json", f"pending-squash-{pr}.bundle", f"guidance-{pr}.md", f"repair-notes-{pr}.md", f"owner-continue-{pr}",
             f"fixcount-{pr}", f"github-ci-only-{pr}", "fix-round-limit",
             f"ESCALATE-{pr}"]
    names += sorted(p.name for p in root.glob(f"guidance-used-{pr}-*.md"))
    result = {}
    for name in names:
        path = root / name
        if path.is_symlink():
            raise ValueError("symlink state")
        try:
            before = path.stat()
        except FileNotFoundError:
            result[name] = None
            continue
        data = path.read_bytes()
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise ValueError("state moved during read")
        result[name] = dict(data=base64.b64encode(data).decode(), sha256=hashlib.sha256(data).hexdigest(), mtime_ns=after.st_mtime_ns)
    if not result[f"evidence-{pr}.md"] or not result[f"evidence-{pr}.md"]["data"]:
        raise ValueError("required authoritative evidence missing")
    return result
try:
    with (root/".claimlock.mutex").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        records = scan()
        if records != scan():
            raise ValueError("state revision changed during snapshot")
    payload = json.dumps(records, sort_keys=True).encode()
    print(json.dumps(dict(pr=pr, sha256=hashlib.sha256(payload).hexdigest(), records=records)))
except (OSError, ValueError) as error:
    print(f"authoritative state unavailable: {error}", file=sys.stderr)
    sys.exit(1)
PYSNAPSHOT
  then rm -f "$snapshot"; return 1; fi
  python3 "$D/sup/claim_snapshot.py" "$snapshot" "$S" "$1"
  rc=$?; rm -f "$snapshot"; return "$rc"
}
# Lesson 209: archive and verify admission on khalidWorks before implementation; preserve append-only records.
