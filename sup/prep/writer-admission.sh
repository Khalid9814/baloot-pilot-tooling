writer_admission_before() { # Every implementation/conflict/self-check/gate/hook writer enters here.
  case "${ISOLATION_FLOW:-prep-implementation}" in prep-library|prep-review) return 0 ;; esac
  local pr=${fixpr:-${adopt:-${_initial_disposition_pr:-}}} identity old="$W/writer-admission-before.md"
  claim_fence "$pr" || return 1
  if [ -n "$pr" ] && [ -z "${LA_TC:-}" ]; then
    la_load_pr "$pr" || return 1
    [ -n "${LA_TC:-}" ] || la_transition_pr "$pr" legacy || return 1
  fi
  [ -n "${LA_TC:-}" ] && [ -s ".autopilot/$LA_TC-libadmit.md" ] || return 1
  if [ -s "$W/libadmit-frozen.md" ]; then cmp -s "$W/libadmit-frozen.md" ".autopilot/$LA_TC-libadmit.md" || return 1; fi
  cp ".autopilot/$LA_TC-libadmit.md" "$old" || return 1
  { printf 'PHASE A: library admission ONLY. The following writer task is read-only context; its implementation, commit and round-verdict instructions belong to the later writer, not this phase.\n<writer-context>\n'
    sed '/^MANDATORY: end this round by writing .autopilot\/round-verdict.json /d' "$2"
    printf '</writer-context>\nAPPEND only missing LIBRARY_ADMISSION entries to .autopilot/%s-libadmit.md, preserving every existing byte. If the existing admission covers this writer, leave it unchanged: it is the admission for this round. No other file edits, including round-verdict.json. If any required API remains unadmitted, report LIBRARY_ADMISSION_MISSING or STATE: DEPENDENCY_REQUEST and stop.\n' "$LA_TC"
    printf 'Finish with ONLY a JSON admission receipt in your final response (do not write a receipt file): {"verdict":"ADMITTED","paths":[],"admission_sha256":"<sha256 of .autopilot/%s-libadmit.md>","reason":"<why the admission covers this writer>"}. For unchanged admission paths MUST be []; if you appended entries paths MUST be [".autopilot/%s-libadmit.md"]. ADMITTED confirms coverage, not a source change. The pilot verifies the receipt and archived SHA before starting the writer.\n' "$LA_TC" "$LA_TC"
  } > "$W/writer-admission.md"
  rm -f "$W/writer-admission.out"
  identity=$(phase_a_identity ".autopilot/$LA_TC-libadmit.md") || return 1
  ISOLATION_FLOW=prep-library EFFORT=medium codex_run "$1" "$W/writer-admission.md" "$W/writer-admission.out"
  [ "$(phase_a_identity ".autopilot/$LA_TC-libadmit.md")" = "$identity" ] || return 1
  cmp -s -n "$(stat -c %s "$old")" "$old" ".autopilot/$LA_TC-libadmit.md" || return 1
  ! grep -qE '^STATE: *DEPENDENCY_REQUEST' ".autopilot/$LA_TC-libadmit.md" "$W/writer-admission.out" || return 1
  python3 - "$W/writer-admission.out" "$old" ".autopilot/$LA_TC-libadmit.md" <<'PYADMITTED' || return 1
import hashlib, json, sys
from pathlib import Path
try:
    receipt = json.loads(Path(sys.argv[1]).read_text())
    before, admitted = (Path(p).read_bytes() for p in sys.argv[2:])
    paths = [] if before == admitted else [sys.argv[3]]
    if (not isinstance(receipt, dict) or receipt.get('verdict') != 'ADMITTED'
            or receipt.get('paths') != paths
            or receipt.get('admission_sha256') != hashlib.sha256(admitted).hexdigest()
            or not isinstance(receipt.get('reason'), str) or not receipt['reason'].strip()):
        raise ValueError('missing or invalid writer admission receipt')
except (OSError, ValueError, UnicodeError, RecursionError):
    sys.exit(1)
PYADMITTED
  if ! cmp -s "$old" ".autopilot/$LA_TC-libadmit.md"; then
    la_archive "$LA_TC" shared-writer-phaseA "$pr" || return 1
    LA_NEW=1
  fi
  # Verify the persisted archive even when this writer required no new entry.
  [ "$(la_get "$LA_TC/latest.md" | sha256sum | cut -d' ' -f1)" = "$(sha256sum ".autopilot/$LA_TC-libadmit.md" | cut -d' ' -f1)" ] || return 1
  cp ".autopilot/$LA_TC-libadmit.md" "$W/libadmit-frozen.md" || return 1
  writer_admission_recover "$pr" || return 1
  printf '\nFrozen pre-code admission: .autopilot/%s-libadmit.md. Do not edit it; if an API is missing report LIBRARY_ADMISSION_MISSING and leave that part unchanged.\n' "$LA_TC" >> "$2"
}
writer_admission_recover() { # Close only the metadata-only contract incident, after renewed admission succeeds.
  [ -n "$1" ] || return 0
  python3 - "$S" "$1" "$LA_TC" "$W/writer-admission.out" "$W/libadmit-frozen.md" <<'PYADMISSIONRECOVERY'
import hashlib, json, sys
from pathlib import Path
state, pr, tc, receipt, frozen = sys.argv[1:]
for marker in Path(state).glob('ESCALATE-task-task-incident-*'):
    if '.handled-' in marker.name:
        continue
    recovery = Path(state) / marker.name.removeprefix('ESCALATE-task-')
    try:
        if marker.read_text() != f'TASK RECOVERY: admission-before-writer; recovery={recovery}; pr={pr}\n':
            continue
        fields = dict(line.split(': ', 1) for line in (recovery/'incident').read_text().splitlines())
        if fields.get('reason') != 'admission-before-writer' or fields.get('capture_rc') != '0':
            continue
        if any((recovery/name).read_bytes() for name in ('work.patch', 'index.patch', 'untracked.list')) or (recovery/'history.bundle').exists():
            continue
        logs = recovery/'logs'
        admitted = Path(frozen).read_bytes()
        if any((logs/name).read_bytes() != admitted for name in (tc+'-libadmit.md', 'libadmit-frozen.md', 'writer-admission-before.md')):
            continue
        verdict = json.loads((logs/'round-verdict.json').read_text())
        if verdict.get('verdict') != 'CHANGED' or verdict.get('paths') != ['.autopilot/round-verdict.json']:
            continue
        # Keep the entire recovery packet/logs and the escalation bytes. Use the
        # existing handled-marker convention only after fresh, archived coverage.
        saved_receipt = recovery/'writer-admission-receipt.json'
        saved_receipt.write_bytes(Path(receipt).read_bytes())
        (recovery/'resolution').write_text('Verified writer admission after phase-A contract fix; sha256: '+hashlib.sha256(admitted).hexdigest()+'\nreceipt: '+str(saved_receipt)+'\n')
        marker.rename(marker.with_name(marker.name+'.handled-admission-contract'))
    except (OSError, ValueError, TypeError, AttributeError):
        continue # Unrelated or incomplete custody still needs recovery.
PYADMISSIONRECOVERY
}
writer_admission_after() {
  case "${ISOLATION_FLOW:-prep-implementation}" in prep-library|prep-review) return 0 ;; esac
  cmp -s "$W/libadmit-frozen.md" ".autopilot/$LA_TC-libadmit.md"
}
codex_run() { # dir, prompt-file, out-file
  local _cl0 _crc _start _input _input_fd _repair_effect=0; _start=$(git -C "$1" rev-parse HEAD) || return 1
  writer_admission_before "$1" "$2" || { task_incident admission-before-writer "$_start"; exit 0; }
  _input=$(mktemp "$W/.writer-input.XXXXXX") || return 1
  cat "$2" "$D/rules/reuse-before-invent.md" "$D/rules/library-docs.md" "$D/rules/before-push.md" "$D/rules/heavy-check-lock.md" "$D/rules/standing-lessons.md" $( [ -s "$S/ci-feedback-learned.md" ] && echo "$S/ci-feedback-learned.md" ) > "$_input" || { rm -f "$_input"; return 1; }
  repair_guidance_append "$_input" || { rm -f "$_input"; return 1; }
  # Unlink BEFORE hashing or RPC. Both reservation and child consume this inode,
  # never a pathname that another process could replace during central custody.
  exec {_input_fd}<"$_input" || return 1
  rm -f "$_input" || { exec {_input_fd}<&-; return 1; }
  repair_writer_reserve "$1" "/proc/$$/fd/$_input_fd" || { exec {_input_fd}<&-; task_incident repair-accounting-before-writer "$_start"; exit 0; }
  case "${ISOLATION_FLOW:-prep-implementation}" in
    prep-library|prep-review) ;; *) [ -z "${fixpr:-${adopt:-${_initial_disposition_pr:-}}}" ] || _repair_effect=1 ;;
  esac
  [ "$_repair_effect" = 0 ] || REPAIR_WRITER_UNCERTAIN=1
  _cl0=$(stat -c %s "$3.log" 2>/dev/null || echo 0)
  # Library/review preserve their accounting exemptions, but every actual
  # child still needs the canonical Task's effect fence before execution.
  local -a _task_writer=(task_effect "${fixpr:-${adopt:-}}" writer)
  "${_task_writer[@]}" timeout 5400 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow "${ISOLATION_FLOW:-prep-implementation}" --workspace "$W" --docs -- codex exec --skip-git-repo-check -m "${CODEX_MODEL:-$MODEL}" -c model_reasoning_effort="${EFFORT:-medium}" \
    -c sandbox_workspace_write.network_access=true --add-dir "$W/gitdir" --add-dir "$W" --add-dir "$HOME/.cache/baloot-gate-slots" "${DOCS_FLAGS[@]}" \
    -s workspace-write -C "$1" -o "$3" - <&"$_input_fd" >> "$3.log" 2>&1
  _crc=$?
  exec {_input_fd}<&-
  CODEX_LOG_OFFSET=$_cl0; CODEX_RUN_RC=$_crc
  if [ "$_repair_effect" = 1 ] && repair_writer_finished "$3.log" "$_cl0" "$_crc"; then REPAIR_WRITER_UNCERTAIN=0; fi
  writer_admission_after || { task_incident frozen-admission-changed "$_start"; exit 0; }
  # A session banner proves launch only. Partial/timed-out tasks cannot authorize
  # any consumer of phase-A artifacts, commits, reviews or publication.
  if [ "$_crc" != 0 ] || [ ! -s "$3" ] || ! python3 "$D/sup/launch_accounting.py" --session-ran "$3.log" "$_cl0" "$_crc"; then
    if python3 "$D/sup/launch_accounting.py" "$3.log" "$_cl0" "$_crc"; then log "INFRA: model completion is unproved; any reserved repair round remains charged"; fi
    cd "$1" || exit 1
    task_incident "model-incomplete-rc-$_crc" "$_start" || log "INFRA: incomplete capture; original work retained in $1"
    for _ip in ${fixpr:-} ${adopt:-}; do
      [ -s "$S/ESCALATE-$_ip" ] || printf '%s\n' "$_ip model-incomplete ${BALOOT_HOST:-khalidWorks}:${TASK_INCIDENT:-$W}" > "$S/ESCALATE-$_ip"
      task_pr_publish "$_ip" gh pr edit "$_ip" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
      mirror_esc "$_ip"
    done
    exit 0
  fi
  [ "$_repair_effect" = 0 ] || REPAIR_WRITER_UNCERTAIN=0 # Existing completion predicate passed.
  return 0
}

# Fix-round verdicts are data, never shell input. Invalid records are unclassified.
