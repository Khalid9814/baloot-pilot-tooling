# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Sourced by gate.sh (owner 2026-11-02 ~20:30Z: «نخفف الضغط»). Two things:
# 1. gate_summary: a SHORT file (<= 200 lines) per gate run: one line per command (PASS/FAIL/INFRA + duration),
#    and for each failure only its first 15 and last 25 output lines, plus the path of the full log. Agents read it first.
# 2. Infrastructure failures (a command killed by the 2400 s timeout, or the gate-lock wait timing out) are NOT code
#    failures: they are retried once without Codex instead of costing a Codex fix round.
gate_summary() { # $1 = gate.log -> stdout (<= 200 lines)
  awk -v LOG="$1" '
    function emit(s) { if (++printed <= 200) print s }
    function flush(   i, s, e) {
      if (cmd == "") return
      st = failed ? (timedout || cmd ~ /gate lock/ ? "INFRA" : "FAIL") : "PASS"
      line[++L] = sprintf("%-5s %5ss  %s", st, dur, substr(cmd, 1, 150))
      if (failed) {
        det[++D] = "## " st ": " substr(cmd, 1, 150)
        e = (n < 15 ? n : 15); for (i = 1; i <= e; i++) det[++D] = "  " substr(buf[i], 1, 220)
        if (n > 40) det[++D] = "  ... (" (n - 40) " lines omitted; full output in " LOG ")"
        s = (n > 40 ? n - 24 : 16); for (i = s; i <= n; i++) if (i > 15) det[++D] = "  " substr(buf[i], 1, 220)
      }
      cmd = ""; failed = 0; timedout = 0; dur = 0; n = 0; delete buf
    }
    /^### TIMEOUT/ { timedout = 1; next }  # lesson 41: explicit exit-124 marker from gate_run
    /^### FAILED/ { failed = 1; next }
    /^### took / { dur = $3; sub(/s$/, "", dur); dur = dur + 0; flush(); next }  # numeric (string compare made "5" >= 2395)
    /^### / { flush(); cmd = substr($0, 5); next }
    { buf[++n] = $0 }
    END {
      flush()
      p = 0; f = 0; inf = 0
      for (i = 1; i <= L; i++) { if (line[i] ~ /^PASS/) p++; else if (line[i] ~ /^INFRA/) inf++; else f++ }
      emit("# Local CI gate summary: " p " passed, " f " failed, " inf " infrastructure")
      emit("Full log (read only the section you need): " LOG)
      emit("")
      for (i = 1; i <= L; i++) emit(line[i])
      if (D) { emit(""); emit("# Failures (first 15 + last 25 lines each)") }
      for (i = 1; i <= D; i++) emit(det[i])
    }' "$1"
}

gate_only_infra() { # $1 = gate.log -> 0 when every failure is an infrastructure failure
  local s; s=$(gate_summary "$1")
  grep -q '^INFRA' <<<"$s" && ! grep -q '^FAIL ' <<<"$s"
}

gate_save_abort() { # phase, command rc, log; terminal: callers must not clean/squash/push.
  local phase=$1 command_rc=$2 output=$3 recovery capture_rc=0 head='unknown'
  # Retain independent captures even if an earlier task incident already exists.
  if recovery=$(mktemp -d "${S:-$W}/gate-save-failure.XXXXXX"); then
    head=$(git rev-parse HEAD) || capture_rc=1
    git diff --no-ext-diff --no-textconv --binary --cached HEAD > "$recovery/index.patch" || capture_rc=1
    git diff --no-ext-diff --no-textconv --binary > "$recovery/worktree.patch" || capture_rc=1
    git ls-files --others --exclude-standard -z > "$recovery/untracked.list" || capture_rc=1
    tar --null --verbatim-files-from -T "$recovery/untracked.list" -cf "$recovery/untracked.tar" 2> "$recovery/tar.log" || capture_rc=1
    cp "$output" "$recovery/command.log" || capture_rc=1
    git status --porcelain=v1 -z > "$recovery/status.z" || capture_rc=1
    printf 'phase: %s\ncommand_rc: %s\nhead: %s\nworktree: %s\nrun: %s\ncapture_rc: %s\n' \
      "$phase" "$command_rc" "$head" "$PWD" "$W" "$capture_rc" > "$recovery/incident" || capture_rc=1
    # Patches restore index then working tree; untracked.tar restores new files.
    # The original checkout (including Git metadata/unpublished commits) stays intact.
    [ "$capture_rc" != 0 ] || printf '%s\n' "$head" > "$recovery/complete" || capture_rc=1
    printf 'TASK RECOVERY: gate-save-%s; recovery=%s; pr=%s\n' \
      "$phase" "$recovery" "${pr:-${fixpr:-${adopt:-${newpr:-}}}}" \
      > "${S:-$W}/ESCALATE-task-${recovery##*/}" || capture_rc=1
    log "gate save refused ($phase rc=$command_rc); recovery=$recovery capture_rc=$capture_rc; original checkout retained at $PWD" || true
  else
    log "gate save refused ($phase rc=$command_rc); capture unavailable; original checkout retained at $PWD; log=$output" || true
  fi
  # A return is insufficient: some callers squash before inspecting gate status.
  # Existing EXIT traps may also retain task custody; none may receive success.
  exit 70
}

gate_save_clean() { # phase, optional command log; never send unsaved work to cleanup.
  local phase=$1 output=${2:-$W/gate-save-$1.log} status rc
  if status=$(git status --porcelain=v1 --untracked-files=all 2>> "$output"); then
    [ -n "$status" ] || return 0
    printf 'Unsaved changes after %s:\n%s\n' "$phase" "$status" >> "$output"
    gate_save_abort "$phase-dirty" 1 "$output"
  else
    rc=$?; gate_save_abort "$phase-status" "$rc" "$output"
  fi
}

gate_save_commit() { # phase, message, stage-all (0/1); preserve all failed writes.
  local phase=$1 message=$2 stage=$3 output rc merge_head
  output=$(mktemp "$W/gate-save-$phase.XXXXXX.log") || gate_save_abort "$phase-log" 1 /dev/null
  if merge_head=$(git rev-parse --git-path MERGE_HEAD 2>> "$output"); then
    if [ -e "$merge_head" ]; then
      echo 'Unfinished merge retained; refusing automatic abort or commit.' >> "$output"
      gate_save_abort "$phase-merge" 1 "$output"
    fi
  else
    rc=$?; gate_save_abort "$phase-gitdir" "$rc" "$output"
  fi
  if [ "$stage" = 1 ]; then
    if git add -A >> "$output" 2>&1; then :; else rc=$?; gate_save_abort "$phase-add" "$rc" "$output"; fi
  fi
  if git diff --cached --quiet >> "$output" 2>&1; then
    gate_save_clean "$phase" "$output"; return 0
  else
    rc=$?
    [ "$rc" = 1 ] || gate_save_abort "$phase-index" "$rc" "$output"
  fi
  if git commit -q -m "$message" >> "$output" 2>&1; then
    gate_save_clean "$phase" "$output"
  else
    rc=$?; gate_save_abort "$phase-commit" "$rc" "$output"
  fi
}

gate_repair_writer() { # A secondary writer has the same typed stop boundary as a repair round.
  local output="$W/gate-writer.log" rc
  : > "$output" || gate_save_abort writer-log 1 /dev/null
  if [ -e .autopilot/round-verdict.json ]; then
    cp .autopilot/round-verdict.json "$W/gate-prior-verdict.json" >> "$output" 2>&1 || gate_save_abort writer-archive 1 "$output"
  fi
  rm -f .autopilot/round-verdict.json "$W/gate-fix.out" >> "$output" 2>&1 || gate_save_abort writer-reset 1 "$output"
  printf '%s\n' 'MANDATORY: write a fresh .autopilot/round-verdict.json: {"verdict":"CHANGED|SCOPE_UPDATE_REQUIRED|LIBRARY_ADMISSION_MISSING|MAIN_DEFECT|STALE|NEEDS_SUPERVISOR|AUTHORITY","paths":["repaired file"],"reason":"exact result and blockers"}. CHANGED requires a completed in-scope repair. All other verdicts stop this secondary gate repair for supervisor handling. Never report CHANGED while blocked. The verdict is ignored pilot metadata, not a commit.' >> "$W/gate-fix.md" || gate_save_abort writer-prompt 1 "$output"
  if codex_run "$W/repo" "$W/gate-fix.md" "$W/gate-fix.out" workspace-write; then :
  else rc=$?; printf 'Worker failed: rc=%s\n' "$rc" >> "$output"; gate_save_abort writer-exit "$rc" "$output"; fi
  cat "$W/gate-fix.out" .autopilot/round-verdict.json >> "$output" 2>/dev/null || true
  [ -s "$W/gate-fix.out" ] || gate_save_abort writer-output 1 "$output"
  if python3 - .autopilot/round-verdict.json >> "$output" 2>&1 <<'PY_GATE_VERDICT'
import json, posixpath, sys
from pathlib import Path
def unique(pairs):
    row = {}
    for key, value in pairs:
        if key in row: raise ValueError('duplicate verdict key')
        row[key] = value
    return row
try:
    path = Path(sys.argv[1])
    if path.is_symlink(): raise ValueError('symlink verdict')
    row = json.loads(path.read_text(), object_pairs_hook=unique)
    if (not isinstance(row, dict) or set(row) != {'verdict', 'paths', 'reason'} or
        row['verdict'] != 'CHANGED' or not isinstance(row['reason'], str) or not row['reason'].strip() or
        not isinstance(row['paths'], list) or not row['paths'] or
        any(not isinstance(p, str) or not p.strip() for p in row['paths']) or
        all(posixpath.normpath(p).startswith('.autopilot/') for p in row['paths'])):
        raise ValueError('secondary repair incomplete, invalid or requires supervisor')
except (OSError, ValueError, TypeError) as error:
    print(error, file=sys.stderr); sys.exit(1)
PY_GATE_VERDICT
  then :; else rc=$?; gate_save_abort writer-verdict "$rc" "$output"; fi
}

gate_and_fix() { # after the commit, before the push: 0 = gate passes, possibly after one Codex fix round
  if declare -F regen_generated > /dev/null && regen_generated; then
    gate_save_commit generated "chore: regenerate generated artifacts (autopilot)" 0
  fi
  gate_save_clean initial
  local_gate && { log "local CI gate passed"; return 0; }
  if gate_only_infra "$W/gate.log"; then
    # Lesson 48 (slot 1 queued 86 min): the in-place retry kept the heavy-check slot for a second 40 min run while every other
    # slot waited. An infra-only result now ends the round at once: gate_failed records "(checks-infra" (not a fix round,
    # lesson 41) and the PR re-queues behind the others (fair order, lesson 36).
    log "local CI gate hit only infrastructure failures (timeout/lock); freeing the heavy-check slot and re-queueing (no Codex, not a fix round)"
    return 1
  fi
  log "local CI gate failed ($(grep -c '^### FAILED' "$W/gate.log") checks); Codex fixing"
  gate_summary "$W/gate.log" > .autopilot/local-gate-summary.md
  cp "$W/gate.log" .autopilot/local-gate-full.log
  gate_failures "$W/gate.log" | tail -400 > .autopilot/local-gate.log
  local GATE_RERUN_LINE="After all edits: git add -A; if you changed packages/game-protocol/src run npm run generate:game-protocol; git add -A; re-run each command marked ### FAILED (heavy ones through bash /home/khalid/work/baloot-autopilot3/heavy.sh) LAST; do not run the full gate.py (the autopilot re-runs it right after you, lesson 42)."
  local _cp=${pr:-${fixpr:-${adopt:-}}}
  [ -n "$_cp" ] && [ -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ] && GATE_RERUN_LINE="Owner exception (#1527 c6699296350) for this PR: do NOT run gate.py or any heavy suite locally. Re-run only the failing light command(s) and the focused tests of files you changed, plus git diff --check; GitHub CI judges heavy lanes after push."
  printf '%s\n' \
    "The local CI gate failed on your commit. These are the same commands as the GitHub CI jobs that need no database." \
    "READ FIRST: .autopilot/local-gate-summary.md (<= 200 lines: every command with PASS/FAIL and duration, first+last lines of each failure)." \
    "Only if you need more, open the matching section of .autopilot/local-gate.log (failing sections) or .autopilot/local-gate-full.log (everything) with a bounded read (grep -n / sed -n ranges), never the whole file." \
    "Read AGENTS.md and run its Git checks. Fix the ROOT cause of every failure properly: never skip or disable tests," \
    "never weaken checks, lint rules, types or assertions. Re-run each failing command to prove it passes (heavy commands through the gate lock), then commit." \
    "Use the frozen .autopilot admission file supplied by the pilot. The pilot runs append-only phase A and archives it before this repair; repeat LIBRARY_ADMISSION and the repair note in the PR body." \
    "$GATE_RERUN_LINE" \
    "Do not push." > "$W/gate-fix.md"
  gate_repair_writer
  rm -f .autopilot/local-gate-full.log
  gate_save_commit repair "fix: local CI gate findings (autopilot)" 1
  local_gate && { log "local CI gate passed after fix"; return 0; }
  return 1
}

gate_failed() { # pr: pushed but the local gate still fails -> back to needs-fix with the SHORT summary as evidence
  local pr=$1
  if grep -q '^### FAILED: pr-size' "$W/gate.log"; then
    { echo "# Why PR #$pr left the queue (split-checkpoint: pr-size)"; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
    declare -F repair_checkpoint > /dev/null && repair_checkpoint "$pr" size "$S/evidence-$pr.md" || return 1
    if [ "$REPAIR_CHECKPOINT_OUTCOME" != same-authorized-checkpoint ]; then
      gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:escalated > /dev/null || return 1
      log "PR #$pr exceeds the PR size limit; escalated for a split (lesson 196)"
      return 0
    fi
    # Reuse permits further repair, never treating the failed size gate as PASS.
    gh pr edit "$pr" -R "$R" --remove-label autopilot:escalated > /dev/null || return 1
  fi
  if gate_only_infra "$W/gate.log"; then
    # Lesson 41: only infrastructure failures (timeout / gate lock): NOT a PR defect. "(checks-infra" is not counted as a fix
    # round (prep.sh) and a no-change round re-queues it so the gate simply runs again.
    { echo "# Why PR #$pr left the queue (checks-infra: local CI gate timed out, NOT a code failure, $(date -u +%FT%TZ))"
      echo "Every real check passed or did not run; the gate hit only infrastructure limits. Make NO code change for this."
      echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
    # Lesson 93 (owner 2026-11-09 «اعتمد الفحص الخفيف بعد انقطاعين»): after the 2nd infrastructure-only timeout of this PR, its
    # local gate becomes the light gate; the heavy lanes are judged by the FULL GitHub CI, which stays required before merge.
    local _it; _it=$(( $(cat "$S/infra-timeouts-$pr" 2>/dev/null || echo 0) + 1 )); echo "$_it" > "$S/infra-timeouts-$pr"
    local _nlt; _nlt=$(gh pr view "$pr" -R "$R" --json title -q .title 2>/dev/null)
    for _c in $(cat "$S/no-light-gate-codes" 2>/dev/null); do case "$_nlt" in *"($_c"*) _it=0 ;; esac; done  # lesson 118: never for HIGH-risk families
    # Lesson 239: two independent reviews (Claude v49, Codex v50) read the owner's 2026-11-09 answer as possibly scoped to the four PRs
    # named in the question; until OWN-PAST-CONFIRM (20b) is answered in chat (ledger line "OWNER chat LIGHT-GATE-2T"), fail closed:
    # no automatic light gate after two timeouts (the PR keeps re-running the heavy gate; timeouts stay non-counting infra).
    grep -qE "^- 20[0-9-]+T[0-9:]+Z OWNER chat LIGHT-GATE-2T Question: «[^»]+» Answer verbatim: «(نعم|اعتمد|اعتمده|موافق)»" /home/khalid/work/codex-tasks/claude-ledger.md 2>/dev/null || _it=0
    if [ "$_it" -ge 2 ] && [ ! -e "$S/github-ci-only-$pr" ]; then
      if ! PYTHONDONTWRITEBYTECODE=1 python3 -B "${D:-${BASH_SOURCE[0]%/*}}/sup/decision_inventory.py" run "$S" -- bash -c 'echo "owner 2026-11-09 light gate after 2 local timeouts (lesson 93); full GitHub CI still required" > "$1"' _ "$S/github-ci-only-$pr"; then log "PR #$pr: could not record light gate; refusing"; return 1; fi; log "PR #$pr: 2 local gate timeouts; light local gate from now on, heavy lanes judged by GitHub CI (owner 2026-11-09)"
    fi
  else
    rm -f "$S/infra-timeouts-$pr"
  { echo "# Why PR #$pr left the queue (checks: local CI gate, $(date -u +%FT%TZ))"
    echo "The local CI gate (GitHub CI commands that need no database) still fails after one fix round:"
    echo; gate_summary "$W/gate.log"; } > "$S/evidence-$pr.md"
  fi
  local evidence_head; evidence_head=$(git -C "$W/repo" rev-parse HEAD) || return 1
  python3 "${D:-${BASH_SOURCE[0]%/*}}/sup/primary_evidence.py" seal "$S/evidence-$pr.md" "$pr" "$evidence_head" "${W##*/}" || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    . "$D/sup/primary-evidence.sh"
    mirror_primary_evidence "$pr" || return 1
  fi
  gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null
  log "PR #$pr local CI gate still failing; back to needs-fix"
}
