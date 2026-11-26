# LIBRARY_ADMISSION: attempt receipts | Python@3.12 json | json.dumps/json.loads |
#   Python 3.12 Library Reference, json, checked 2026-11-26 | sup/prep/writer-verification.sh
# LIBRARY_ADMISSION: input digests | Python@3.12 hashlib | hashlib.sha256 |
#   Python 3.12 Library Reference, hashlib, checked 2026-11-26 | sup/prep/writer-verification.sh
# LIBRARY_ADMISSION: custody copies | Python@3.12 shutil | shutil.copy2 |
#   Python 3.12 Library Reference, shutil, checked 2026-11-26 | sup/prep/writer-verification.sh
# LIBRARY_ADMISSION: git identity | Python@3.12 subprocess | subprocess.check_output |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-26 | sup/prep/writer-verification.sh
fix_verdict() {
  python3 - "$1" <<'PYVERDICT'
import json, posixpath, sys
try:
    with open(sys.argv[1], encoding='utf-8') as f:
        obj = json.load(f)
    allowed = {'CHANGED', 'SCOPE_UPDATE_REQUIRED', 'LIBRARY_ADMISSION_MISSING',
               'MAIN_DEFECT', 'STALE', 'NEEDS_SUPERVISOR', 'AUTHORITY'}
    if (not isinstance(obj, dict) or not isinstance(obj.get('verdict'), str)
            or obj['verdict'] not in allowed or not isinstance(obj.get('paths'), list)
            or not all(isinstance(p, str) for p in obj['paths'])
            or not isinstance(obj.get('reason'), str) or not obj['reason'].strip()):
        raise ValueError('invalid verdict')
    if (obj['verdict'] == 'CHANGED' and obj['paths']
            and all(posixpath.normpath(p) == '.autopilot/round-verdict.json' for p in obj['paths'])):
        raise ValueError('verdict metadata is not a source change')
    # Missing/unknown blocker classes retain the legacy escalation disposition.
    if obj['verdict'] == 'NEEDS_SUPERVISOR' and obj.get('blocker') == 'OUTSIDE_SANDBOX_VERIFICATION':
        print('OUTSIDE_SANDBOX_VERIFICATION')
    else:
        print(obj['verdict'])
except (OSError, ValueError, UnicodeError, RecursionError):
    pass
PYVERDICT
}

# Typed verification handoff: the writer requests a pilot gate, never publication authority.
writer_verification_check() { # verdict, baseline; validate every committed path, including renames/deletions.
  python3 - "$D/sup" "$1" "$2" .autopilot/task-packet.md <<'PYWRITERSCOPE'
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
from nochange_preflight import outside, packet_paths
from pathlib import Path
try:
    verdict = json.loads(Path(sys.argv[2]).read_text())
    base = sys.argv[3]
    def git(*args):
        return subprocess.check_output(['git', *args])
    git('merge-base', '--is-ancestor', base, 'HEAD')
    if git('status', '--porcelain', '--untracked-files=all').strip():
        raise ValueError('writer must leave a clean committed tree')
    commits = git('rev-list', '--first-parent', base+'..HEAD').decode().splitlines()
    paths = set()
    for commit in commits:
        parents = git('rev-list', '--parents', '-n', '1', commit).decode().split()[1:]
        if len(parents) != 1:
            # Custody may include the pilot's pre-writer merge of main. Prove
            # that exact automatic tree; a merge cannot smuggle writer edits.
            if len(parents) != 2:
                raise ValueError('unsupported merge in writer history')
            git('merge-base', '--is-ancestor', parents[1], 'origin/main')
            tree = git('merge-tree', '--write-tree', *parents).decode().splitlines()[0]
            if tree != git('rev-parse', commit+'^{tree}').decode().strip():
                raise ValueError('main merge includes unverified resolution edits')
            continue
        paths.update(p.decode() for p in git('diff-tree', '--no-commit-id', '--name-only',
                                            '--no-renames', '-r', '-m', '-z', commit).split(b'\0') if p)
    expected = packet_paths(Path(sys.argv[4]).read_text())
    declared = verdict['paths']
    if not paths or not declared or not expected or outside(paths | set(declared), expected, ''):
        raise ValueError('missing repair or committed/declared paths outside EXPECTED_FILES')
    if not set(declared).issubset(paths):
        raise ValueError('verdict paths do not identify the committed repair')
    if not git('diff', '--name-only', base, 'HEAD', '--', *sorted(paths)).strip():
        raise ValueError('writer commits contain no remaining repair')
except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(1)
PYWRITERSCOPE
}
writer_verification_attempt() { # Durable exact-input attempt, independent of writer/no-change counters.
  python3 - "$D/sup" "$S" "$fixpr" "$W" "$1" "${2:-}" \
    "${WRITER_ATTEMPT:-}" "${WRITER_VERIFICATION_BASE:-$FIX_START_HEAD}" <<'PYVERIFYATTEMPT'
import hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from pr_lifecycle import save
sup, state, pr, work, op, status, attempt, base = sys.argv[1:]
work, state, sup = Path(work), Path(state), Path(sup)
def sha(raw): return hashlib.sha256(raw).hexdigest()
if op == 'begin':
    def git(ref): return subprocess.check_output(['git', 'rev-parse', ref], text=True).strip()
    paths = {n:Path('.autopilot')/n for n in ('task-packet.md', 'pr-body-current.md',
             'pr-body-update.md', 'round-verdict.json', 'supervisor-guidance.md')}
    paths.update({n:work/n for n in ('libadmit-frozen.md', 'setup-tree')})
    paths.update({n:sup/n for n in ('author_selfcheck.py', 'nochange_preflight.py', 'primary_evidence.py')})
    paths.update({n:sup.parent/n for n in ('prep.sh', 'gate.sh', 'gate-summary.sh')})
    paths['companion-gate.py'] = Path(os.environ.get('CODEX_TASKS_DEVTOOLS', '/home/khalid/work/codex-tasks/devtools'))/'gate.py'
    paths['requirements'] = state/('required-'+pr+'.txt')
    inputs = {name:sha(path.read_bytes()) if path.is_file() else None for name,path in paths.items()}
    binding = dict(head=git('HEAD'), main=git('origin/main'), base=base,
                   generation=str(sup.resolve().parent), inputs=inputs)
    key = sha(json.dumps(binding, sort_keys=True).encode())
    root = state/'writer-verification'/pr
    root.mkdir(parents=True, exist_ok=True)
    path = root/(key+'.json')
    row = dict(version=1, key=key, binding=binding, status='running', run=str(work))
    try:
        with path.open('x') as stream:
            json.dump(row, stream, sort_keys=True)
            stream.flush(); os.fsync(stream.fileno())
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    except FileExistsError:
        print(path)
        sys.exit(3) # Failed or interrupted identical input needs changed inputs/reconciliation.
    print(path)
else:
    path = Path(attempt)
    row = json.loads(path.read_text())
    if row['status'] != 'running': raise ValueError('attempt already terminal')
    archive = path.with_suffix('')
    archive.mkdir()
    for source in [work/n for n in ('writer-verification-checks.log', 'gate.log', 'body-assembly.json')] + [
            Path('.autopilot/pr-body-update.md'), Path('.autopilot/pr-body-current.md'), work/'libadmit-frozen.md']:
        if source.is_file(): shutil.copy2(source, archive/source.name)
    row.update(status=status, artifacts={p.name:sha(p.read_bytes()) for p in archive.iterdir()})
    save(path, row, durable=True)
PYVERIFYATTEMPT
  local rc=$?
  if [ "$1" = finish ] && [ "${2:-}" != published ]; then
    # Even HEAD movement during the gate must enter custody before returning.
    writer_verification_capture || return 1
    writer_verification_alert "$2"
  fi
  return "$rc"
}
writer_verification_capture() { # Replace stale custody before any verification exit.
  local previous=${WRITER_RECOVERY:-} head captured
  head=$(git rev-parse HEAD) || return 1
  if [ -n "$previous" ] && [ "$(sed -n 's/^head: //p' "$previous/incident")" = "$head" ]; then
    TASK_INCIDENT=$previous
    return 0
  fi
  TASK_INCIDENT=""
  if ! task_incident "existing-pr-$fixpr-OUTSIDE_SANDBOX_VERIFICATION" "${WRITER_VERIFICATION_BASE:-$FIX_START_HEAD}"; then
    TASK_INCIDENT=$previous
    return 1
  fi
  captured=$TASK_INCIDENT
  # This receipt admits CHANGED replacement writers to the same restore path;
  # restore still verifies their history, scope, admission and remote ancestry.
  printf '%s\n' "$head" > "$captured/verification-captured-head" &&
    sync -f "$captured" || { TASK_INCIDENT=$previous; return 1; }
  # syncfs covers the bundle, logs, receipt and escalation directory entry. Keep
  # the previous incident unresolved until all replacement custody is durable.
  [ -z "$previous" ] || writer_verification_resolved "custody retained in $captured" || return 1
  WRITER_RECOVERY=$captured
}
writer_verification_alert() { # wake-supervisor deduplicates this exact attempt/reason.
  wake_sup "writer-verification-$fixpr-${WRITER_ATTEMPT##*/}" \
    "PR #$fixpr: outside-sandbox verification blocked ($1). Attempt: $WRITER_ATTEMPT; custody: ${WRITER_RECOVERY:-$TASK_INCIDENT}"
}
writer_verification_round() { # Run once outside the writer sandbox; no second writer/no-change accounting.
  local head body=.autopilot/pr-body-current.md rc recovery
  WRITER_ATTEMPT=""
  writer_verification_capture || return 1
  if [ -n "${SELFTRIAGE:-}" ] && grep -q '^NEEDS SUPERVISOR:' .autopilot/self-triage.md 2>/dev/null; then
    fix_escalate NEEDS_SUPERVISOR 'Self-triage requires a supervisor decision.'; return 1
  fi
  claim_fence "$fixpr" || return 1
  writer_verification_check .autopilot/round-verdict.json "${WRITER_START_HEAD:-${WRITER_VERIFICATION_BASE:-$FIX_START_HEAD}}" || {
    fix_escalate SCOPE_UPDATE_REQUIRED 'Verification handoff refused: no clean, in-scope committed repair.'; return 1;
  }
  [ ! -s .autopilot/pr-body-update.md ] || body=.autopilot/pr-body-update.md
  setup_tree || return 1
  python3 "$D/sup/author_selfcheck.py" --assemble "$body" "$W/libadmit-frozen.md" \
    "$W/body-assembly.json" .autopilot/pr-body-current.md 2> "$W/writer-verification-checks.log"
  rc=$?
  if [ "$rc" != 0 ]; then
    la_load_pr "$fixpr"
    local load_rc=$?
    local authority=0
    if [ "$load_rc" = 0 ]; then
      case "$LA_LOAD_RESULT" in
        modern)
          if [ -n "$LA_TC" ] && cmp -s "$W/libadmit-frozen.md" ".autopilot/$LA_TC-libadmit.md"; then
            authority=1
          fi
          ;;
        legacy)
          if [ -z "$LA_TC" ] && [ -s "$W/admission-legacy-$fixpr" ] &&
            [ -s "$W/libadmit-frozen.md" ]
          then
            authority=1
          fi
          ;;
      esac
    else
      case "$LA_LOAD_RESULT" in
        transport-error)
          return 1
          ;;
      esac
    fi
    local refusal=ADMISSION_AUTHORITY_MISSING
    if [ "$authority" = 1 ]; then
      refusal=ADMISSION_BODY_REPAIR_UNAVAILABLE
    fi
    WRITER_ATTEMPT=$(writer_verification_attempt begin)
    rc=$?
    if [ "$rc" = 3 ]; then
      TASK_INCIDENT=${WRITER_RECOVERY:-${TASK_INCIDENT:-}}
      log "PR #$fixpr: identical verification attempt blocked: $WRITER_ATTEMPT"
      writer_verification_alert "$refusal"
      return 1
    fi
    [ "$rc" = 0 ] || return 1
    writer_verification_attempt finish "$refusal" || return 1
    log "PR #$fixpr: body assembly refused; retained $refusal attempt $WRITER_ATTEMPT"
    return 1
  fi
  WRITER_ATTEMPT=$(writer_verification_attempt begin); rc=$?
  if [ "$rc" = 3 ]; then
    # The original incident/repair remains authoritative. No new incident,
    # writer, owner question or verification execution for identical inputs.
    TASK_INCIDENT=${WRITER_RECOVERY:-${TASK_INCIDENT:-}}
    log "PR #$fixpr: identical verification attempt blocked: $WRITER_ATTEMPT"
    writer_verification_alert "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["status"])' "$WRITER_ATTEMPT")"
    return 1
  fi
  [ "$rc" = 0 ] || return 1
  # Re-run the deterministic writer checks before spending a heavy lane. The
  # normal gpush path still checks requirements, authorship, draft and final HEAD.
  if ! git diff --check origin/main || ! timeout 900 python3 "$D/sup/author_selfcheck.py" \
      "$PWD" .autopilot/task-packet.md "$body" "$W/libadmit-frozen.md" .autopilot/supervisor-guidance.md > "$W/writer-verification-checks.log" 2>&1; then
    writer_verification_attempt finish checks-failed || return 1
    log "PR #$fixpr: deterministic writer checks failed; retained attempt $WRITER_ATTEMPT"
    return 1
  fi
  head=$(git rev-parse HEAD) || return 1
  local_gate; rc=$?
  [ "$(git rev-parse HEAD)" = "$head" ] || {
    writer_verification_attempt finish head-moved; return 1;
  }
  if [ "$rc" != 0 ]; then
    grep -q '^### FAILED:' "$W/gate.log" || {
      writer_verification_attempt finish collection-failed; return 1;
    }
    gate_failed "$fixpr" || { writer_verification_attempt finish evidence-failed; return 1; }
    if [ "$head" = "$(git rev-parse "origin/$br")" ]; then
      writer_verification_attempt finish gate-failed || return 1
      writer_verification_release && writer_verification_resolved 'published head has fresh gate failure evidence'
      return 1
    fi
    # Preserve the unpublished commit AND exact-head evidence for the next tick.
    # Each new capture is immutable; an older recovery is retired only after
    # its replacement custody and sealed evidence have been saved successfully.
    recovery=$TASK_INCIDENT
    cp "$S/evidence-$fixpr.md" "$recovery/verification-evidence.md" &&
      cp "$S/evidence-$fixpr.md.identity.json" "$recovery/verification-evidence.md.identity.json" &&
      python3 "$D/sup/primary_evidence.py" verify "$recovery/verification-evidence.md" "$fixpr" "$head" || return 1
    printf '%s\n' "$head" > "$recovery/verification-failed-head" || return 1
    writer_verification_attempt finish gate-failed || return 1
    [ "$WRITER_RECOVERY" = "$recovery" ] || writer_verification_resolved "evidence retained in $recovery" || return 1
    writer_verification_release || return 1
    log "PR #$fixpr: outside-sandbox gate failed; fresh primary evidence retained for the next writer; no no-change round"
    return 1
  fi
  record_gate_pass || { writer_verification_attempt finish receipt-failed; return 1; }
  gpush -q origin "HEAD:$br" || { writer_verification_attempt finish publication-failed; return 1; }
  writer_verification_attempt finish published || return 1
  [ -z "${WRITER_RECOVERY:-}" ] || writer_verification_resolved published || return 1
  mark_prepared "$fixpr"
}
writer_verification_release() { # Release only this incident's decision-needed escalation, never a policy/owner hold.
  if [ "$(cat "$S/ESCALATE-$fixpr" 2>/dev/null)" = "$fixpr decision-needed $S/evidence-$fixpr.md" ] || [ "$(cat "$S/ESCALATE-$fixpr" 2>/dev/null)" = "$fixpr decision-needed $S/repair-notes-$fixpr.md" ]; then
    lease_publish gh pr edit "$fixpr" -R "$R" --remove-label autopilot:escalated --add-label autopilot:needs-fix > /dev/null || return 1
    rm -f "$S/ESCALATE-$fixpr"
  fi
}
writer_verification_resolved() {
  [ -n "${WRITER_RECOVERY:-}" ] || return 0
  [ -e "$S/ESCALATE-task-${WRITER_RECOVERY##*/}" ] || { WRITER_RECOVERY=""; return 0; }
  printf 'Outside-sandbox verification: %s\nhead: %s\nrun: %s\n' "$1" "$(git rev-parse HEAD)" "$W" > "$WRITER_RECOVERY/resolution" || return 1
  mv "$S/ESCALATE-task-${WRITER_RECOVERY##*/}" "$S/ESCALATE-task-${WRITER_RECOVERY##*/}.handled-verification" || return 1
  WRITER_RECOVERY=""
}
writer_verification_candidates() { # Only complete typed incidents; one explicitly authorized legacy receipt.
  python3 - "$S" "$D/sup" "${BALOOT_HOST:-khalidWorks}" <<'PYWRITERRECOVERY'
import hashlib, json, re, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
from primary_evidence import verify
state = Path(sys.argv[1])
for marker in sorted(state.glob('ESCALATE-task-task-incident-*')):
    if '.handled-' in marker.name:
        continue
    recovery = state / marker.name.removeprefix('ESCALATE-task-')
    try:
        fields = dict(line.split(': ', 1) for line in (recovery/'incident').read_text().splitlines())
        match = re.fullmatch(r'existing-pr-(\d+)-(NEEDS_SUPERVISOR|OUTSIDE_SANDBOX_VERIFICATION)', fields['reason'])
        if not match or fields.get('capture_rc') != '0' or not (recovery/'history.bundle').is_file():
            continue
        pr = match[1]
        if marker.read_text() != f'TASK RECOVERY: {fields["reason"]}; recovery={recovery}; pr={pr}\n':
            continue
        raw = (recovery/'logs/round-verdict.json').read_bytes()
        verdict = json.loads(raw)
        typed = verdict.get('verdict') == 'NEEDS_SUPERVISOR' and verdict.get('blocker') == 'OUTSIDE_SANDBOX_VERIFICATION'
        if (match[2] == 'OUTSIDE_SANDBOX_VERIFICATION' and verdict.get('verdict') in ('CHANGED', 'NEEDS_SUPERVISOR')
                and (recovery/'verification-captured-head').is_file()
                and (recovery/'verification-captured-head').read_text().strip() == fields['head']):
            typed = True
        if (match[2] == 'OUTSIDE_SANDBOX_VERIFICATION' and verdict.get('verdict') in ('CHANGED', 'NEEDS_SUPERVISOR')
                and (recovery/'verification-failed-head').is_file()
                and (recovery/'verification-failed-head').read_text().strip() == fields['head']
                and verify(recovery/'verification-evidence.md', pr, fields['head'])):
            typed = True # Pilot sealed a failed gate after the next repair writer.
        # Owner's #1726 recovery request admits these exact retained bytes only.
        # This is a migration receipt, not prose-based classification of legacy verdicts.
        legacy = (sys.argv[3] == 'khalidWorks' and pr == '1726' and recovery.name == 'task-incident-slot6.rz41uq'
                  and fields['head'] == '9dbc76e796cdc47e2e6ea292a9e3207199386ee6'
                  and hashlib.sha256(raw).hexdigest() == 'ad66aca7dac5d734cbd29081dafd84c34973b3095a7a938562dc0315e1296d29')
        esc = state / ('ESCALATE-'+pr)
        if esc.exists() and esc.read_text() not in (f'{pr} decision-needed {state}/evidence-{pr}.md\n', f'{pr} decision-needed {state}/repair-notes-{pr}.md\n'):
            continue
        if typed or legacy:
            print(pr, recovery)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        continue
PYWRITERRECOVERY
}
writer_verification_restore() { # Fresh claimed clone + freshly authorized repair packet.
  local head base path
  head=$(sed -n 's/^head: //p' "$WRITER_RECOVERY/incident")
  base=$(sed -n 's/^base: //p' "$WRITER_RECOVERY/incident")
  [[ "$head" =~ ^[0-9a-f]{40}$ ]] && [[ "$base" =~ ^[0-9a-f]{40}$ ]] || return 1
  git bundle verify "$WRITER_RECOVERY/history.bundle" > "$W/recovery-bundle.log" 2>&1 &&
    git fetch -q "$WRITER_RECOVERY/history.bundle" HEAD &&
    [ "$(git rev-parse FETCH_HEAD)" = "$head" ] &&
    git merge-base --is-ancestor "origin/$br" "$head" &&
    git merge --ff-only "$head" > "$W/recovery-restore.log" 2>&1 || return 1
  cp "$WRITER_RECOVERY/logs/round-verdict.json" .autopilot/round-verdict.json || return 1
  writer_verification_check .autopilot/round-verdict.json "$base" || return 1
  WRITER_VERIFICATION_BASE=$base
  la_load_pr "$fixpr" && [ -n "$LA_TC" ] &&
    cmp -s "$W/libadmit-retrieved.md" "$WRITER_RECOVERY/logs/libadmit-frozen.md" &&
    cp "$W/libadmit-retrieved.md" "$W/libadmit-frozen.md" || return 1
  for path in pr-body-current.md pr-body-update.md; do
    [ ! -f "$WRITER_RECOVERY/logs/$path" ] || cp "$WRITER_RECOVERY/logs/$path" ".autopilot/$path" || return 1
  done
  if [ "$(cat "$WRITER_RECOVERY/verification-failed-head" 2>/dev/null)" = "$head" ]; then
    python3 "$D/sup/primary_evidence.py" verify "$WRITER_RECOVERY/verification-evidence.md" "$fixpr" "$head" &&
      cp "$WRITER_RECOVERY/verification-evidence.md" "$S/evidence-$fixpr.md" &&
      cp "$WRITER_RECOVERY/verification-evidence.md.identity.json" "$S/evidence-$fixpr.md.identity.json" &&
      cp "$S/evidence-$fixpr.md" .autopilot/fix-evidence.md || return 1
    local limit ceiling
    limit=$(cat "$S/fix-round-limit" 2>/dev/null || echo 5)
    [[ "$limit" =~ ^[1-9][0-9]*$ ]] || return 1
    ceiling=$limit
    if [ "$cnt" -ge "$limit" ]; then
      ceiling=$(owner_grant continue "$fixpr" "$cnt" "$limit") || return 1
      [ "$cnt" -lt "$ceiling" ] || return 1
    fi
    WRITER_RECOVERY_FAILED=1
    writer_verification_release || return 1
  else
    writer_verification_round
    return 2 # Completed the verification attempt; no writer this tick.
  fi
}

