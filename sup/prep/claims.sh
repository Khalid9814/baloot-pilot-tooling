lifecycle() { # Authoritative host; each operation takes the central claim mutex.
  local op=$1 pr=$2 sig=${3:-}
  # Ask only after the incident bytes have been published by the stop path.
  if [ "$op" = ask-continue ]; then
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      $KW_SSH "python3 '${KW_S%/baloot-state}/sup/owner_continuation.py' '$KW_S' '$pr'"
    else python3 "$D/sup/owner_continuation.py" "$S" "$pr"; fi
    return
  fi
  if [ "$op" = ask-scope ]; then
    local encoded
    encoded=$(printf '%s' "$sig" | base64 | tr -d '\n') || return 1
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      printf '%s' "$encoded" | $KW_SSH "python3 '${KW_S%/baloot-state}/sup/prep/scope_delivery.py' '$KW_S' '$pr'"
    else printf '%s' "$encoded" | python3 "$D/sup/prep/scope_delivery.py" "$S" "$pr"; fi
    return
  fi
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "python3 '${KW_S%/baloot-state}/sup/pr_lifecycle.py' '$KW_S' '$pr' '$op' '$sig' sknana '$$' '${CLAIM_GENERATION:-}'"
  else python3 "$D/sup/pr_lifecycle.py" "$S" "$pr" "$op" "$sig" khalidWorks $$ "${CLAIM_GENERATION:-}"; fi
}
lease_publish() { # Execute the mutation while the central claim mutex stays held.
  local pr=${_review_pr:-${fixpr:-${adopt:-${_initial_disposition_pr:-}}}}
  if [ -z "$pr" ]; then "$@"; return; fi
  [ -n "${CLAIM_TOKEN:-}" ] || return 1
  if [ "$1" = gh ]; then shift; set -- bash -c 'gh "$@"' _ "$@"; fi
  local -a args=(
    --state "$S"
    --pr "$pr"
    --host "${BALOOT_HOST:-khalidWorks}"
    --pid $$
    --generation "${CLAIM_GENERATION:-}"
    --lease-token
  )
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    args=(
      --state "$KW_S"
      --pr "$pr"
      --host sknana
      --pid $$
      --generation "${CLAIM_GENERATION:-}"
      --ssh "$KW_SSH"
      --lease-token
    )
  fi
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
  CLAIM_TOKEN="$CLAIM_TOKEN" python3 "$D/sup/lease-publish.py" "${args[@]}" -- "$@"
}
claim_fence() {
  local pr=${1:-${_review_pr:-${fixpr:-${adopt:-${_initial_disposition_pr:-}}}}}
  [ -n "$pr" ] || return 0
  [ -n "${CLAIM_GENERATION:-}" ] || return 1
  [ -n "${CLAIM_TOKEN:-}" ] || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local remote_check
    remote_check="bash '${KW_S%/baloot-state}/sup/claim.sh' check '$pr' sknana '$$'"
    remote_check+=" '$CLAIM_GENERATION' lease"
    printf '%s' "$CLAIM_TOKEN" | $KW_SSH "$remote_check"
  else
    printf '%s' "$CLAIM_TOKEN" | bash "$D/sup/claim.sh" check "$pr" khalidWorks $$ "$CLAIM_GENERATION" lease
  fi
}
claim_pr() {
  CLAIM_OUTCOME=observation-failure
  CLAIM_DIAGNOSTIC=""
  # Legacy claim-repair-v1 callers outside prep remain on the 18b allowlist.
  local boot created claim_error claim_status
  claim_error=$(mktemp "${S:-/tmp}/.claim-error.XXXXXX") || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    boot=$(cat /proc/sys/kernel/random/boot_id) || return 1
    created=$(python3 -c 'import psutil,sys;print(psutil.Process(int(sys.argv[1])).create_time())' $$) || return 1
    local remote_claim
    remote_claim="bash '${KW_S%/baloot-state}/sup/claim.sh' claim-repair-leased-v1 '$1' sknana '$$'"
    remote_claim+=" '$boot' '$created'"
    CLAIM_LEASE_RESULT=$($KW_SSH "$remote_claim" 2>"$claim_error") || {
      claim_status=$?
      claim_capture_failure "$claim_status" "$claim_error"
      rm -f "$claim_error"
      if declare -F claim_outcome_record >/dev/null; then
        claim_outcome_record "$1" claim "$1" "$CLAIM_OUTCOME" pending "$CLAIM_DIAGNOSTIC"
      fi
      return 1
    }
  else
    CLAIM_LEASE_RESULT=$(bash "$D/sup/claim.sh" claim-repair-leased-v1 "$1" khalidWorks $$ 2>"$claim_error") || {
      claim_status=$?
      claim_capture_failure "$claim_status" "$claim_error"
      rm -f "$claim_error"
      if declare -F claim_outcome_record >/dev/null; then
        claim_outcome_record "$1" claim "$1" "$CLAIM_OUTCOME" pending "$CLAIM_DIAGNOSTIC"
      fi
      return 1
    }
  fi
  rm -f "$claim_error"
  CLAIM_OUTCOME=claimed
  local -a lease_values
  local lease_lines
  lease_lines=$(printf '%s' "$CLAIM_LEASE_RESULT" | python3 -c '
import json
import sys
record=json.load(sys.stdin)
print(record["holder"]["claim_generation"])
print(record["token"])
') || return 1
  mapfile -t lease_values <<< "$lease_lines"
  [ "${#lease_values[@]}" = 2 ] || return 1
  CLAIM_GENERATION=${lease_values[0]}
  CLAIM_TOKEN=${lease_values[1]}
  if declare -F claim_outcome_resolve >/dev/null; then
    claim_outcome_resolve "$1" || {
      claim_release_after_acquisition_failure "$1"
      return $?
    }
  fi
  unset CLAIM_LEASE_RESULT
  [[ "$CLAIM_GENERATION" =~ ^[0-9a-f]{32}$ ]] && [[ "$CLAIM_TOKEN" =~ ^[0-9a-f]{32}$ ]] || return 1
  if ! claim_fence "$1"; then
    claim_release_after_acquisition_failure "$1"
  fi
}
claim_capture_failure() {
  local claim_status=$1 error=$2 claim_class
  CLAIM_DIAGNOSTIC=$(tail -c 2048 "$error")
  claim_class=$(sed -n 's/^CLAIM_OUTCOME=//p' "$error" | tail -n 1)
  case "$claim_class:$claim_status" in
    held-lease:*) CLAIM_OUTCOME=held-lease ;;
    busy-lease:*) CLAIM_OUTCOME=busy-lease ;;
    *:12) CLAIM_OUTCOME=stopped-incident ;;
    *) CLAIM_OUTCOME=observation-failure ;;
  esac
  [ "$CLAIM_OUTCOME" = observation-failure ] || CLAIM_DIAGNOSTIC=""
}
claim_release_after_acquisition_failure() {
  if release_pr "$1"; then
    unset CLAIM_TOKEN CLAIM_GENERATION CLAIM_LEASE_RESULT
    return 1
  fi
  CLAIM_OUTCOME=cleanup-release-failure
  return 75
}
release_pr() {
  [ -n "${1:-}" ] || return 0
  [ -n "${CLAIM_TOKEN:-}" ] || return 1
  local release_status=0 release_error
  release_error=$(mktemp "${S:-/tmp}/.release-error.XXXXXX") || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local remote_release
    remote_release="bash '${KW_S%/baloot-state}/sup/claim.sh' release $1 sknana $$"
    remote_release+=" ${CLAIM_GENERATION:-} lease"
    if printf '%s' "$CLAIM_TOKEN" | $KW_SSH "$remote_release" 2>"$release_error"; then
      :
    else
      release_status=$?
      CLAIM_DIAGNOSTIC=$(tail -c 2048 "$release_error")
    fi
  else
    local -a release_args=(release "$1" khalidWorks $$ "${CLAIM_GENERATION:-}" lease)
    if printf '%s' "$CLAIM_TOKEN" | bash "$D/sup/claim.sh" "${release_args[@]}" 2>"$release_error"; then
      :
    else
      release_status=$?
      CLAIM_DIAGNOSTIC=$(tail -c 2048 "$release_error")
    fi
  fi
  rm -f "$release_error"
  if [ "$release_status" != 0 ]; then
    claim_outcome_record "$1" release "${CLAIM_GENERATION:-$1}" observation-failure pending "$CLAIM_DIAGNOSTIC"
    return "$release_status"
  fi
  if declare -F claim_outcome_record >/dev/null; then
    claim_outcome_record "$1" release "${CLAIM_GENERATION:-$1}" - delivered "" || return 1
  fi
  return 0
}

claim_outcomes_availability() {
  local remote_probe
  remote_probe="if [ -f '${KW_S%/baloot-state}/sup/claim_outcomes/__init__.py' ]"
  remote_probe+=$'\nthen\n  printf PRESENT\nelse\n  printf MISSING\nfi'
  $KW_SSH "$remote_probe"
}

claim_outcome_record() {
  local pr=$1 operation=$2 incident=$3 outcome=$4 delivery=$5 diagnostic=${6:-}
  [ -n "$pr" ] || return 0
  local state=${S:-/tmp}
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    if [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$state" "$pr" "$operation" "$incident" record \
        "$outcome" pending "$diagnostic" >/dev/null || return 1
    fi
    local availability
    availability=$(claim_outcomes_availability) || return 1
    [ "$availability" = PRESENT ] || return 0
    local remote
    remote="python3 -B '${KW_S%/baloot-state}/sup/claim_outcomes/__init__.py'"
    remote+=" '$KW_S' '$pr' '$operation' '$incident' record '$outcome' '$delivery' --stderr-stdin"
    printf '%s' "$diagnostic" | $KW_SSH "$remote" >/dev/null || return 1
    if [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$state" "$pr" "$operation" "$incident" record \
        "$outcome" "$delivery" "$diagnostic" >/dev/null || return 1
    fi
  else
    [ -f "$D/sup/claim_outcomes/__init__.py" ] || return 0
    python3 -B "$D/sup/claim_outcomes/__init__.py" "$state" "$pr" "$operation" "$incident" record \
      "$outcome" "$delivery" "$diagnostic" >/dev/null
  fi
}

claim_outcome_resolve() {
  local pr=$1 state=${S:-/tmp}
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local availability
    availability=$(claim_outcomes_availability) || return 1
    [ "$availability" = PRESENT ] || return 0
    local remote
    remote="python3 -B '${KW_S%/baloot-state}/sup/claim_outcomes/__init__.py'"
    remote+=" '$KW_S' '$pr' claim - resolve"
    $KW_SSH "$remote" >/dev/null || return 1
    if [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$state" "$pr" claim - resolve >/dev/null || return 1
    fi
  else
    [ -f "$D/sup/claim_outcomes/__init__.py" ] || return 0
    python3 -B "$D/sup/claim_outcomes/__init__.py" "$state" "$pr" claim - resolve >/dev/null
  fi
}

select_claim_candidate() {
  local cand=$1
  if claim_pr "$cand"; then
    fixpr=$cand
    return 0
  else
    local claim_status=$?
    if [ "$claim_status" = 75 ]; then
      fixpr=$cand
      log "PR #$cand claim cleanup release failed; stopping selection with lease tracked"
      return 75
    fi
  fi
  log "PR #$cand $(claim_outcome_description claim); trying the next"
  return 1
}

claim_outcome_description() {
  case "${CLAIM_OUTCOME:-observation-failure}" in
    busy-lease) echo "$1 deferred: busy lease" ;;
    held-lease) echo "$1 deferred: lease held by another worker" ;;
    stopped-incident) echo "$1 refused: stopped incident requires owner disposition" ;;
    *) echo "$1 observation failed: ${CLAIM_DIAGNOSTIC:-details unavailable}" ;;
  esac
}

refresh_claim_state() { # Never start a remote writer from partial/failed state reads.
  local snapshot baseline rc receipt
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  [[ "${1:-}" =~ ^[1-9][0-9]*$ ]] || return 1
  snapshot=$(mktemp "$S/.claim-snapshot-$1.XXXXXX") || return 1
  baseline=$(mktemp "$S/.claim-baseline-$1.XXXXXX") || { rm -f "$snapshot"; return 1; }
  if ! python3 "$D/sup/claim_snapshot.py" baseline "$S" "$1" > "$baseline"; then
    rm -f "$snapshot" "$baseline"; return 1
  fi
  if ! $KW_SSH "python3 '${KW_S%/baloot-state}/sup/claim_snapshot.py' central-snapshot '$KW_S' '$1'" > "$snapshot"; then
    rm -f "$snapshot" "$baseline"; return 1
  fi
  if ! claim_fence "$1"; then
    rm -f "$snapshot" "$baseline"; echo 'claim no longer held' >&2; return 1
  fi
  rm -f -- "$S/.claim-refresh-receipt-$1.json" || { rm -f "$snapshot" "$baseline"; return 1; }
  if ! python3 "$D/sup/claim_snapshot.py" install-if-current "$snapshot" "$S" "$1" "$baseline" "$CLAIM_GENERATION"; then
    rm -f "$snapshot" "$baseline"; return 1
  fi
  receipt="$S/.claim-refresh-receipt-$1.json"
  if ! python3 - "$receipt" "$snapshot" "$baseline" "$1" "$CLAIM_GENERATION" <<'PYRECEIPT'
import json,re,sys
from pathlib import Path
try:
    row=json.loads(Path(sys.argv[1]).read_bytes())
    snapshot=json.loads(Path(sys.argv[2]).read_bytes())
    baseline=json.loads(Path(sys.argv[3]).read_bytes())
    if row.get('pr')!=sys.argv[4] or row.get('generation')!=sys.argv[5]:
        raise ValueError('claim refresh receipt generation mismatch')
    if (row.get('central_revision')!=snapshot.get('sha256') or
            row.get('baseline_revision')!=baseline.get('revision') or
            not isinstance(row.get('installed_revision'),str) or
            not re.fullmatch(r'[0-9a-f]{64}',row['installed_revision'])):
        raise ValueError('claim refresh receipt mismatch')
except FileNotFoundError:
    raise SystemExit('claim refresh receipt missing')
except (OSError,ValueError,TypeError) as error:
    print(error,file=sys.stderr);raise SystemExit(1)
PYRECEIPT
  then rm -f "$snapshot" "$baseline"; return 1; fi
  rc=$?; rm -f "$snapshot" "$baseline"; return "$rc"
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
