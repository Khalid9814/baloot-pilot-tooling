lifecycle() { # Authoritative host; each operation takes the central claim mutex.
  local op=$1 pr=$2 sig=${3:-}
  # Ask only after the incident bytes have been published by the stop path.
  if [ "$op" = ask-continue ]; then
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      $KW_SSH "python3 '$D/sup/owner_continuation.py' '$KW_S' '$pr'"
    else python3 "$D/sup/owner_continuation.py" "$S" "$pr"; fi
    return
  fi
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "python3 '$D/sup/pr_lifecycle.py' '$KW_S' '$pr' '$op' '$sig' sknana '$$' '${CLAIM_GENERATION:-}'"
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
    $KW_SSH "bash '$D/sup/claim.sh' check '$pr' sknana '$$' '$CLAIM_GENERATION'"
  else bash "$D/sup/claim.sh" check "$pr" khalidWorks $$ "$CLAIM_GENERATION"; fi
}
claim_pr() {
  local boot created
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    boot=$(cat /proc/sys/kernel/random/boot_id) || return 1
    created=$(python3 -c 'import psutil,sys;print(psutil.Process(int(sys.argv[1])).create_time())' $$) || return 1
    CLAIM_GENERATION=$($KW_SSH "bash '$D/sup/claim.sh' claim '$1' sknana '$$' '$boot' '$created'") || return 1
  else CLAIM_GENERATION=$(bash "$D/sup/claim.sh" claim "$1" khalidWorks $$) || return 1; fi
  [[ "$CLAIM_GENERATION" =~ ^[0-9a-f]{32}$ ]]
}
release_pr() { [ -n "${1:-}" ] || return 0; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "bash /home/khalid/work/baloot-autopilot3/sup/claim.sh release $1 sknana $$ ${CLAIM_GENERATION:-}" 2>/dev/null; else bash "$D/sup/claim.sh" release "$1" khalidWorks $$ "${CLAIM_GENERATION:-}"; fi; true; }

refresh_claim_state() { # Never start a remote writer from partial/failed state reads.
  local snapshot rc
  snapshot=$(mktemp "$S/.claim-snapshot-$1.XXXXXX") || return 1
  if ! $KW_SSH "python3 - '$KW_S' '$1'" > "$snapshot" <<'PYSNAPSHOT'
import base64, hashlib, json, sys
from pathlib import Path
root, pr = Path(sys.argv[1]), sys.argv[2]
def scan():
    names = [f"evidence-{pr}.md", f"evidence-{pr}.md.identity.json", f"pending-squash-{pr}.json", f"pending-squash-{pr}.bundle", f"guidance-{pr}.md", f"owner-continue-{pr}",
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
  python3 - "$snapshot" "$S" "$1" <<'PYINSTALL'
import base64, hashlib, json, os, sys, tempfile
from pathlib import Path
snapshot, state, pr = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
staged = []
try:
    obj = json.loads(snapshot.read_bytes())
    records = obj["records"]
    if obj["pr"] != pr or hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest() != obj["sha256"]:
        raise ValueError("snapshot revision mismatch")
    for name, record in records.items():
        if Path(name).name != name or name in (".", ".."):
            raise ValueError("invalid state path")
        path = state / name
        if path.is_symlink():
            raise ValueError("symlink destination")
        if record is None:
            # Never erase a pending local owner stop before its mirror arrives.
            if name == f"ESCALATE-{pr}":
                continue
            staged.append((None, path, None))
            continue
        data = base64.b64decode(record["data"], validate=True)
        if hashlib.sha256(data).hexdigest() != record["sha256"]:
            raise ValueError("state checksum mismatch")
        if name == f"evidence-{pr}.md" and path.exists() and path.stat().st_mtime_ns > record["mtime_ns"] and path.read_bytes() != data:
            raise ValueError("newer local evidence not yet synchronized; reconcile first")
        fd, temporary = tempfile.mkstemp(prefix=".claim-install-", dir=state)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        staged.append((Path(temporary), path, record["mtime_ns"]))
    for temporary, path, stamp in staged:
        if temporary is None:
            path.unlink(missing_ok=True)
        else:
            os.utime(temporary, ns=(stamp, stamp))
            os.replace(temporary, path)
except (OSError, ValueError, KeyError, TypeError) as error:
    print(f"authoritative snapshot not installed: {error}", file=sys.stderr)
    sys.exit(1)
finally:
    for temporary, _, _ in staged:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
PYINSTALL
  rc=$?; rm -f "$snapshot"; return "$rc"
}
# Lesson 209: archive and verify admission on khalidWorks before implementation; preserve append-only records.
