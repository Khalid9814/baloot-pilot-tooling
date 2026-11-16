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
  local pr=${fixpr:-${adopt:-${_initial_disposition_pr:-}}}
  if [ -z "$pr" ]; then task_effect "" publish "$@"; return; fi
  if [ "$1" = gh ]; then shift; set -- bash -c 'gh "$@"' _ "$@"; fi
  local -a args=(--state "$S" --pr "$pr" --host "${BALOOT_HOST:-khalidWorks}" --pid $$ --generation "${CLAIM_GENERATION:-}")
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then args=(--state "$KW_S" --pr "$pr" --host sknana --pid $$ --generation "${CLAIM_GENERATION:-}" --ssh "$KW_SSH"); fi
  local expected_head="" push_branch upstream result_head
  if [ "$1" = git ] && [ "${2:-}" = push ]; then
    push_branch=${br:-}
    if [ -z "$push_branch" ]; then
      push_branch=$(git symbolic-ref --quiet --short HEAD) || return 1
      upstream=$(git rev-parse --symbolic-full-name '@{upstream}') || return 1
      [ "$upstream" = "refs/remotes/origin/$push_branch" ] || return 1
    fi
    expected_head=$(git rev-parse --verify "refs/remotes/origin/$push_branch^{commit}") || return 1
  elif [ -d "${W:-/nonexistent}/repo" ]; then expected_head=$(git -C "$W/repo" rev-parse HEAD) || return 1; fi
  [ -z "$expected_head" ] || args+=(--expected-head "$expected_head")
  if [ "$1" = git ] && [ "${2:-}" = push ]; then
    result_head=$(git rev-parse --verify 'HEAD^{commit}') || return 1
    args+=(--result-head "$result_head")
  fi
  task_effect "$pr" publish python3 "$(task_code_root)/sup/lease-publish.py" "${args[@]}" -- "$@"
}
claim_fence() {
  local pr=${1:-${fixpr:-${adopt:-${_initial_disposition_pr:-}}}}
  if [ -z "$pr" ]; then task_fence ""; return; fi
  task_fence "$pr" || return 1
  [ -n "${CLAIM_GENERATION:-}" ] || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' check '$pr' sknana '$$' '$CLAIM_GENERATION'"
  else bash "$(task_code_root)/sup/claim.sh" check "$pr" khalidWorks $$ "$CLAIM_GENERATION"; fi
}
claim_pr() {
  local boot created
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    boot=$(cat /proc/sys/kernel/random/boot_id) || return 1
    created=$(python3 -c 'import psutil,sys;print(psutil.Process(int(sys.argv[1])).create_time())' $$) || return 1
    CLAIM_GENERATION=$($KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' claim-task-repair-v2 '$1' sknana '$$' '$boot' '$created'") || return 1
  else CLAIM_GENERATION=$(bash "$(task_code_root)/sup/claim.sh" claim-task-repair-v2 "$1" khalidWorks $$) || return 1; fi
  [[ "$CLAIM_GENERATION" =~ ^[0-9a-f]{32}$ ]]
}
release_pr() { [ -n "${1:-}" ] || return 0; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "bash '${KW_S%/baloot-state}/sup/claim.sh' release $1 sknana $$ ${CLAIM_GENERATION:-}" 2>/dev/null; else bash "$(task_code_root)/sup/claim.sh" release "$1" khalidWorks $$ "${CLAIM_GENERATION:-}"; fi; true; }

refresh_claim_state() { # Never start a remote writer from partial/failed state reads.
  local snapshot rc
  snapshot=$(mktemp "$S/.claim-snapshot-$1.XXXXXX") || return 1
  if ! $KW_SSH "python3 - '$KW_S' '$1'" > "$snapshot" <<'PYSNAPSHOT'
import base64, fcntl, hashlib, json, sys
from pathlib import Path
root, pr = Path(sys.argv[1]), sys.argv[2]
sys.path.insert(0,str(root.parent/'sup'))
def scan():
    names = [f"evidence-{pr}.md", f"evidence-{pr}.md.identity.json", f"pending-squash-{pr}.json", f"pending-squash-{pr}.bundle", f"guidance-{pr}.md", f"repair-notes-{pr}.md", f"owner-continue-{pr}",
             f"fixcount-{pr}", f"pr-lifecycle-{pr}.json", f"github-ci-only-{pr}", "fix-round-limit",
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
    from repair_projection import claim_source
    return claim_source(root,pr,result)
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

repair_rpc() { # Payload bytes are hex: never interpolate JSON prose into remote shell.
  local op=$1 pr=$2 payload; shift 2
  payload=$(python3 - "$@" <<'PYREPAIRRPC'
import json,sys
row=dict(item.split('=',1) for item in sys.argv[1:])
if 'ordinal' in row:row['ordinal']=int(row['ordinal'])
print(json.dumps(row,sort_keys=True,separators=(',',':')).encode().hex())
PYREPAIRRPC
  ) || return 1
  lifecycle "$op" "$pr" "$payload"
}
repair_count_current() {
  local row
  row=$(repair_rpc round-view "$1") || return 1
  python3 -c 'import json,sys;print(json.load(sys.stdin)["round_receipt"]["count"])' <<< "$row"
}
repair_checkpoint() { # Central immutable incident and identical compatibility projection.
  local pr=$1 kind=$2 evidence=$3 signature head row
  head=${_evidence_head:-}
  [ -n "$head" ] || head=$(git -C "${W:-.}/repo" rev-parse HEAD) || return 1
  signature=$(python3 "$D/sup/nochange_preflight.py" signature "$evidence" --head "$head") || return 1
  [[ "$signature" =~ ^[0-9a-f]{64}$ ]] || return 1
  REPAIR_CHECKPOINT_OUTCOME=unverified
  row=$(repair_rpc checkpoint "$pr" "kind=$kind" "inputs_sha256=$signature") || return 1
  REPAIR_CHECKPOINT_OUTCOME=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["round_receipt"]["outcome"])' <<< "$row") || return 1
  case "$REPAIR_CHECKPOINT_OUTCOME" in stopped|same-authorized-checkpoint) ;; *) return 1 ;; esac
  repair_checkpoint_project "$pr" "$row"
}

repair_checkpoint_project() {
  local pr=$1 row=$2
  [ "$(python3 -c 'import json,sys;print(int(json.load(sys.stdin)["stopped"]))' <<< "$row")" = 1 ] || return 0
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  python3 - "$S/ESCALATE-$pr" "$row" <<'PYREPAIRCHECKPOINT'
import json,sys
from pathlib import Path
path=Path(sys.argv[1]);row=json.loads(sys.argv[2])
checkpoint=row.get("round_receipt",{}).get("checkpoint")
if checkpoint is None:checkpoint=next(item for item in row["checkpoints"] if item["id"]==row["checkpoint"])
marker=checkpoint["marker"]
# A worker projection carries central bytes; it cannot overwrite another incident.
if marker is None:sys.exit(0)
if path.is_symlink():raise ValueError('symlink incident projection')
raw=path.read_bytes() if path.exists() else None
target=marker.encode();prior=checkpoint["prior_escalation"]
expected=bytes.fromhex(prior) if prior is not None else None
if raw not in (expected,target):raise ValueError('worker incident projection changed outside checkpoint transaction')
if raw!=target:path.write_bytes(target)
PYREPAIRCHECKPOINT
}

repair_writer_reserve() { # First real writer reserves one round; later writers are bounded substeps.
  case "${ISOLATION_FLOW:-prep-implementation}" in prep-library|prep-review) return 0 ;; esac
  local pr=${fixpr:-${adopt:-${_initial_disposition_pr:-}}} head prompt row launch
  [ -n "$pr" ] || return 0 # Initial task implementation has no existing PR repair budget.
  head=$(git -C "$1" rev-parse HEAD) || return 1
  prompt=$(sha256sum "$2" | cut -d' ' -f1) || return 1
  [ -n "${REPAIR_GUIDANCE_SHA:-}" ] || return 1
  if [ -z "${REPAIR_ATTEMPT:-}" ]; then
    row=$(repair_rpc round-reserve "$pr" "head=$head" "inputs_sha256=$prompt" "guidance_sha256=$REPAIR_GUIDANCE_SHA") || return 1
    REPAIR_ATTEMPT=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["round_receipt"]["attempt"])' <<< "$row") || return 1
    [[ "$REPAIR_ATTEMPT" =~ ^[0-9a-f]{64}$ ]] || return 1
    REPAIR_ATTEMPT_PR=$pr; REPAIR_STEP=0
  fi
  [ "$REPAIR_ATTEMPT_PR" = "$pr" ] || return 1
  REPAIR_STEP=$((REPAIR_STEP + 1))
  row=$(repair_rpc round-step "$pr" "attempt=$REPAIR_ATTEMPT" "ordinal=$REPAIR_STEP" \
    "head=$head" "prompt_sha256=$prompt" "guidance_sha256=$REPAIR_GUIDANCE_SHA" "flow=${ISOLATION_FLOW:-prep-implementation}") || return 1
  launch=$(python3 -c 'import json,sys;print("yes" if json.load(sys.stdin)["round_receipt"]["launch"] is True else "no")' <<< "$row") || return 1
  [ "$launch" = yes ] # A replayed reservation is observation, never another launch.
}
repair_round_complete() { # Must run before releasing the exact original process lease.
  [ -n "${REPAIR_ATTEMPT:-}" ] || return 0
  local head status=interrupted
  head=$(git -C "${FIX_REPO:-$W/repo}" rev-parse HEAD) || return 1
  # Completion describes the writer effect, not success of subsequent gates or
  # the shell. A definite failed environment round still needs reviewed credit.
  [ "${REPAIR_WRITER_UNCERTAIN:-1}" != 0 ] || status=completed
  repair_rpc round-complete "$REPAIR_ATTEMPT_PR" "attempt=$REPAIR_ATTEMPT" "status=$status" "head=$head" > /dev/null || {
    log "PR #$REPAIR_ATTEMPT_PR: completion unresolved; central reservation remains charged"; return 1;
  }
}

repair_credit_regated() {
  local pr=$1 head=$2 row run sha
  row=$(repair_rpc round-view "$pr") || return 1
  [ "$(python3 -c 'import json,sys;print(int(json.load(sys.stdin)["round_receipt"]["regate_required"]))' <<< "$row")" = 1 ] || return 0
  run=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["run"])' "$S/evidence-$pr.md.identity.json") || return 1
  sha=$(sha256sum "$S/evidence-$pr.md" | cut -d' ' -f1) || return 1
  repair_rpc round-regated "$pr" "head=$head" "run=$run" "sha256=$sha" > /dev/null
}

repair_guidance_pending() {
  local row
  row=$(repair_rpc round-view "$1") || return 1
  python3 -c 'import json,sys;print(int(json.load(sys.stdin)["round_receipt"]["guidance_pending"]))' <<< "$row"
}

repair_guidance_append() { # Use the immutable captured bytes, never re-read mutable guidance for a prompt.
  case "${ISOLATION_FLOW:-prep-implementation}" in prep-library|prep-review) return 0 ;; esac
  local pr=${fixpr:-${adopt:-${_initial_disposition_pr:-}}}
  [ -n "$pr" ] || return 0
  if [ -z "${REPAIR_GUIDANCE_CAPTURE:-}" ]; then
    standing_guidance "$pr" "$W/standing-guidance.md" || [ "${REPAIR_GUIDANCE_FILE_SHA:-invalid}" = - ] || return 1
  fi
  python3 - "$D/sup" "${REPAIR_GUIDANCE_CAPTURE:-}" "${REPAIR_GUIDANCE_FILE_SHA:-invalid}" "$1" <<'PYGUIDANCEINPUT'
import hashlib,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from repair_lifecycle.records import read
raw=read(Path(sys.argv[2]),16*1024*1024,missing=None) if sys.argv[2] else None
if raw is None:raise ValueError('captured delivered guidance missing')
identity=hashlib.sha256(raw).hexdigest() if raw else '-'
if identity!=sys.argv[3]:raise ValueError('captured delivered guidance changed')
with open(sys.argv[4],'ab') as stream:
    if raw:stream.write(b'\n'+raw)
PYGUIDANCEINPUT
}

repair_writer_finished() {
  python3 - "$D/sup" "$1" "$2" "$3" <<'PYWRITERFINISHED'
import sys
sys.path.insert(0,sys.argv[1])
from repair_lifecycle.results import finished
try:valid=finished(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]))
except (OSError,ValueError,TypeError,KeyError):valid=False
sys.exit(0 if valid else 1)
PYWRITERFINISHED
}


task_code_root() { # Literal independently selected origin; D remains runtime.
  printf '%s\n' "${_prep_code_origin:-$D}"
}

task_effect() { # Actual Task child identity is durable before any initial or bound effect.
  [ "${BALOOT2_SHADOW:-1}" = 0 ] || return 1
  local pr=$1 kind=$2 context=""; shift 2
  if [ "${1:-}" = gh ]; then shift; set -- bash -c 'gh "$@"' _ "$@"; fi
  if [ -n "${TASK_LEASE_RECORD:-}" ]; then
    context=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;r=json.load(sys.stdin);print(json.dumps(dict(task_code=r["task_code"],generation=r["generation"],host=r["host"],identity={k:r["identity"][k] for k in ("pid","boot","created")})))') || return 1
  fi
  local -a args=(--state "$S" --kind "$kind" --host "${BALOOT_HOST:-khalidWorks}" --pid $$ --context "$context")
  [ -z "$pr" ] || args+=(--pr "$pr" --generation "${CLAIM_GENERATION:-}")
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    task_producer_run || return 1
    args=(--state "$KW_S" --kind "$kind" --host sknana --pid $$ --context "$context" --ssh "$KW_SSH" --worker-state "$S" --worker-slot "${SLOT:-0}")
    [ -z "$pr" ] || args+=(--pr "$pr" --generation "${CLAIM_GENERATION:-}")
    ( cd "$W/repo" || exit 1
      python3 "$(task_code_root)/sup/task-publish.py" "${args[@]}" -- "$@"
    )
  else
    python3 "$(task_code_root)/sup/task-publish.py" "${args[@]}" -- "$@"
  fi
}

task_fence() {
  [ "${BALOOT2_SHADOW:-1}" = 0 ] || return 1
  local pr=${1:-${fixpr:-${adopt:-}}} context=""
  [ -z "${TASK_LEASE_RECORD:-}" ] || context=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;r=json.load(sys.stdin);print(json.dumps(dict(task_code=r["task_code"],generation=r["generation"],host=r["host"],identity={k:r["identity"][k] for k in ("pid","boot","created")})))') || return 1
  local -a args=(--check --state "$S" --host "${BALOOT_HOST:-khalidWorks}" --pid $$ --context "$context")
  [ -z "$pr" ] || args+=(--pr "$pr" --generation "${CLAIM_GENERATION:-}")
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local quoted; printf -v quoted '%q ' "${args[@]/$S/$KW_S}"
    $KW_SSH "BALOOT2_SHADOW=0 python3 '${KW_S%/baloot-state}/sup/task-publish.py' $quoted"
  else python3 "$(task_code_root)/sup/task-publish.py" "${args[@]}"; fi
}

task_bind_locks() {
  local sid=$1 pr=$2 generation
  generation=$(printf '%s' "$TASK_LEASE_RECORD" | python3 -c 'import json,sys;print(json.load(sys.stdin)["generation"])') || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    task_effect "" bind-locks $KW_SSH "TASK_CUSTODY_CONTEXT='' python3 '${KW_S%/baloot-state}/sup/task_custody.py' bind-locks '$KW_S' '$sid' '$generation' '$pr'"
  else task_effect "" bind-locks python3 "$D/sup/task_custody.py" bind-locks "$S" "$sid" "$generation" "$pr"; fi
}
