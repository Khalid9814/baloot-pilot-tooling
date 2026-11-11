# Shared by the light gate, pre-launch baseline and author self-check. No second test mapper.
gate_pinned_tests() { # base; include staged/unstaged new paths for the author self-check
  local base=$1 path name
  local changed
  changed=$({ git diff --name-only "$base"; git ls-files --others --exclude-standard; } | sort -u)
  { while IFS= read -r path; do
      case "$path" in .github/workflows/*.yml|.github/workflows/*.yaml|scripts/*.mjs|scripts/*.sh)
        name=${path##*/}
        git grep -l -F "$name" -- 'scripts/*.test.mjs' 'scripts/**/*.test.mjs' 'apps/api/src/**/*.ci.spec.ts' 2>/dev/null ;;
      esac
    done <<< "$changed"
    printf '%s\n' "$changed" | grep -E '(^scripts/.+\.test\.mjs|\.ci\.spec\.ts)$'
  } | sort -u | while IFS= read -r path; do [ -f "$path" ] && echo "$path"; done | head -60
}

gate_base_run() { # base, output, argv...; clean checkout INSIDE this run, never the live checkout
  local base=$1 output=$2 root repo=$PWD rc path
  shift 2
  root=$(mktemp -d "$W/baseline-XXXXXX") || return 2
  if ! git worktree add -q --detach "$root/checkout" "$base" 2> "$root/setup.log"; then
    cat "$root/setup.log" > "$output"; rm -rf "$root"; return 2
  fi
  # Same dependency sharing as the original pinned-base comparison, including API workspace deps.
  for path in node_modules apps/api/node_modules; do
    [ "${1:-}" != gate_known_main_run ] || continue
    [ ! -d "$repo/$path" ] || { mkdir -p "$root/checkout/$(dirname "$path")"; ln -s "$repo/$path" "$root/checkout/$path" 2>/dev/null; }
  done
  (cd "$root/checkout" && "$@") > "$output" 2>&1; rc=$?
  git worktree remove --force "$root/checkout" 2>/dev/null
  rm -rf "$root"
  return "$rc"
}

gate_tap_same_failures() { # a timeout/loader error without named TAP assertions proves nothing
  python3 - "$1" "$2" <<'TAP'
import re, sys
from pathlib import Path
def failures(path):
    text = Path(path).read_text(errors='replace')
    if re.search(r'ERR_MODULE_NOT_FOUND|ERR_TEST_FAILURE|SyntaxError|Cannot find module', text):
        return set()
    return set(re.findall(r'^\s*not ok \d+ - (.+)', text, re.M))
a, b = map(failures, sys.argv[1:])
sys.exit(0 if a and a <= b else 1)
TAP
}

gate_pinned_on_base() { # base, file, head TAP; reused verbatim by pre-launch
  local rc
  gate_base_run "$1" "$W/pin-base.tap" timeout 300 node --test --test-reporter=tap "$2"; rc=$?
  [ "$rc" != 0 ] && [ "$rc" != 124 ] && [ "$rc" != 137 ] && [ "$rc" != 2 ] || return 1
  gate_tap_same_failures "$3" "$W/pin-base.tap"
}

gate_known_main_run() { # output; keep the gate's discovery/commands authoritative
  local output=$1
  shift
  # Own installs, as required by gate.py (which rejects shared node_modules symlinks).
  bash "$D/nm-cache.sh" "$PWD" root > "$output.setup" 2>&1 || return 2
  [ ! -f apps/api/package.json ] || bash "$D/nm-cache.sh" "$PWD/apps/api" api >> "$output.setup" 2>&1 || return 2
  BALOOT_GATE_BASELINE_OUT="$W/nochange-baseline.json" BALOOT_GATE_NO_CACHE=1 \
    python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 2400 \
    python3 "$D/sup/nochange_main_gate.py" "$W/nochange-changed.json" > "$output" 2>&1
}

# Sourced by prep.sh. Local CI gate: the GitHub CI commands that need no database, run on the committed
# HEAD before pushing, so a broken commit costs minutes here instead of a full CI cycle.
# Supervisor 2026-11-08 (lesson 42, slot 2 ran 153 min on #1647): agents ran the FULL gate.py themselves and the pilot then ran the
# same gate right after the commit, so every round took a heavy-check slot twice and agents queued for slots for 20-40 min.
# The pilot gate (and its Codex fix pass) stays the authority; agents run only what proves THEIR change.
GATE_PROMPT='SPEED RULE (lesson 113, Aqar addendum 17): run each whole-project check (lint, typecheck, typecheck:specs, build, a full test suite) AT MOST ONCE, after your last edit; never re-run one only to confirm it still passes. While fixing a specific error, run only the affected file(s) or the single failing test. The autopilot re-runs the complete local gate after your commit, so quality is unchanged. EDGE-CASE SELF-REVIEW (lesson 89): before committing, list for each changed function the empty, null, duplicate, stale-stateVersion, wrong-player, hidden-card and timeout inputs, and confirm a test covers each one that applies; add the missing tests. Before you commit, prove your change with FOCUSED checks only: re-run each command that failed in the evidence, the node/vitest tests of the files you changed (through bash /home/khalid/work/baloot-autopilot3/heavy.sh <cmd> when they need a database or a heavy suite), npm run lint when you changed lint-covered files, and git diff --check origin/main. Do NOT run the full gate.py yourself: the autopilot runs the complete Baloot local gate (python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main) right after your commit and gives you its failures if any. Fix the root cause of every failure; never skip/disable tests or weaken checks. Follow /home/khalid/work/baloot-autopilot3/rules/standing-lessons.md, rules/before-push.md and rules/reuse-before-invent.md (LIBRARY_ADMISSION lines go in the PR body only; never create an evidence file in the repository unless EXPECTED_FILES lists it).'
# Owner 2026-11-04 07:05Z («نعم»): library-first rule for every writer task and fix.

# Supervisor 2026-10-30 (root fix, ESCALATE-1745 after 6 rounds): a failing command's output is written BEFORE its
# "### FAILED" marker, but the extract used grep -A40 (lines AFTER the marker), so Codex never saw why a check failed.
# Print each failed section: its command header, the last 60 output lines, then the marker.
gate_failures() { # $1 = gate.log
  awk '/^### /&&!/^### (FAILED|took|TIMEOUT)/{n=0; delete buf; hdr=$0; next}
       /^### FAILED/{print hdr; s=(n>60?n-60:0); for(i=s;i<n;i++) print buf[i]; print; print ""; next}
       /^### (took|TIMEOUT)/{next} {buf[n++]=$0}' "$1"
}

local_gate() { # 0 = every check passed; output in $W/gate.log
  local rc=0 base
  base=$(git merge-base origin/main HEAD)
  : > "$W/gate.log"
  gate_run() {
    local t0=$SECONDS
    export VITEST_MAX_WORKERS=$(bash -c '. "$1" 2>/dev/null; echo "${VITEST_WORKERS:-4}"' _ "$S/load-level" 2>/dev/null || echo 4)  # shared load governor (supervisor 2026-10-30)
    echo "### $1" >> "$W/gate.log"
    # Lesson 41 (#1647): the gate.py slot is taken BEFORE the 2400 s timer (gate_slot_run.py); waiting for a slot held by an
    # agent's own gate.py run no longer turns into a fake INFRA timeout. A real timeout (exit 124) is marked explicitly.
    local _rc
    # Lesson 60 (ESCALATE-1672: sknana got this gate.sh via ap3-sync but not the new devtools file, so every gate "failed" in 0 s
    # and the PR was counted and escalated): use gate_slot_run.py only when it exists on this host; otherwise the old direct run.
    if [[ "$1" == *"/devtools/gate.py"* ]] && [ -f /home/khalid/work/codex-tasks/devtools/gate_slot_run.py ]; then
      /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate_slot_run.py -- timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    else
      timeout 2400 bash -c "$1" >> "$W/gate.log" 2>&1; _rc=$?
    fi
    [ "$_rc" = 124 ] && echo "### TIMEOUT" >> "$W/gate.log"
    if [ "$_rc" != 0 ]; then echo "### FAILED: $1" >> "$W/gate.log"; rc=1; fi
    echo "### took $((SECONDS - t0))s" >> "$W/gate.log"
  }
  # Baloot port: delegate the complete local gate and overlap policy to codex-tasks tools.
  local changed_paths=() task=${BALOOT_TASK:-autopilot-pr-${pr:-${fixpr:-${adopt:-new}}}} self_pr="" _tc
  # Supervisor 2026-11-08 (root fix, B029-1A2-FIX failed overlapcheck as "autopilot-pr-new", so its registered #1527 overlap
  # stack never applied): a new-PR run uses the TASK_CODE its packet declares ($W/task.md) as the overlap self-task.
  if [ -z "${BALOOT_TASK:-}" ] && [ -z "${pr:-${fixpr:-${adopt:-}}}" ] && [ -f "${W:-/nonexistent}/task.md" ]; then
    _tc=$(grep -m1 -oE '^TASK_CODE: *[A-Za-z0-9._-]+' "$W/task.md" | sed 's/^TASK_CODE: *//')
    [ -n "$_tc" ] && task=$_tc
  fi
  _p=${pr:-${fixpr:-${adopt:-}}}; [ -n "$_p" ] && self_pr="--self-pr $_p"
  mapfile -t changed_paths < <(git diff --name-only "$base" HEAD)
  if printf '%s\n' "${changed_paths[@]}" | grep -q '^admin-web/'; then
    gate_run "bash /home/khalid/work/baloot-autopilot3/nm-cache.sh \"$PWD/admin-web\" admin-web > /dev/null"
  fi
  # Ported from Aqar gate (supervisor 2026-11-07): fast test-protection checks first (removed test titles incl. Flutter, removed references,
  # PR size soft limit); justifications are read from the PR body. proven-kept.py is Aqar-only (no state-machine bindings file in Baloot). diff-hygiene (blank lines) is not ported: no Baloot CI rule backs it.
  # Lesson 84 (Aqar transfer item 3): after merging main, package-lock.json may differ from the lock node_modules was installed for;
  # checks/generators on the old tree pass locally and fail on CI. Re-sync (cache hit ~5 s) whenever the stamped key differs.
  local _lsd _lsn _lsk
  for _lsd in "$PWD:root" "$PWD/apps/api:api"; do
    _lsn=${_lsd##*:}; _lsd=${_lsd%:*}; [ -f "$_lsd/package-lock.json" ] || continue
    _lsk=$(printf '%s %s' "$(node -v)" "$(sha256sum "$_lsd/package-lock.json" | cut -d' ' -f1)" | sha256sum | cut -c1-20)
    [ "$(cat "$_lsd/node_modules/.baloot-lock-key" 2>/dev/null)" = "$_lsk" ] || gate_run "bash /home/khalid/work/baloot-autopilot3/nm-cache.sh \"$_lsd\" $_lsn > /dev/null"
  done
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-tests.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-refs.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/pr-size.py $base"
  # Lesson 97 (#1665 self-triage: rul001-give-three.test.mjs ERR_MODULE_NOT_FOUND packages/rule-engine/dist/index.js): the workspace
  # packages are built before their tests in CI (build:rule-engine / build:game-protocol); the local gate must do the same, or every
  # affected-test bundle that imports a built package fails as a fake PR defect.
  for _bs in build:rule-engine build:game-protocol; do
    node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_bs" 2>/dev/null && gate_run "npm run -s $_bs"
  done
  # Lesson (PR #1710 no-change round 3, 2026-11-10: affected API tests failed "Cannot find module '.prisma/client/default'"): CI runs
  # `npm run db:generate` in each project before its tests; the Prisma client is derived from the schema (not the lockfile), and the
  # apps/api cache/npm-ci path never generates it. Generate it in every project that defines db:generate, every gate run, like CI.
  # A stale node_modules/.prisma is removed first: files copied from the read-only shared cache make a second generate fail with EACCES.
  # prisma.config.ts requires DATABASE_URL to be set even for generate (no connection is made); keep a real one, else a placeholder.
  for _gd in "$PWD" "$PWD/apps/api"; do
    [ -f "$_gd/package.json" ] && (cd "$_gd" && node -e 'process.exit((require("./package.json").scripts||{})["db:generate"]?0:1)') 2>/dev/null \
      && gate_run "(cd \"$_gd\" && rm -rf node_modules/.prisma && DATABASE_URL=\"\${DATABASE_URL:-postgresql://gate:gate@127.0.0.1:5432/generate_only}\" npm run -s db:generate > /dev/null && chmod -R u+w node_modules/.prisma)"
    # Lesson 206: the generated client is copied from read-only cache files, so it was read-only and gate.py's OWN later
    # 'Prisma client generation prerequisite' step failed with EACCES (#1710 rounds 4-5: 27 API spec files failed to load).
  done
  gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py \"$PWD\" --base origin/main"
  if [ "${#changed_paths[@]}" -gt 0 ]; then
    # Baloot reason: quote each generated path independently before the gate's bash -c wrapper.
    # Supervisor 2026-11-08 (root fix, no-change rounds): in a fix round only paths NEW relative to the PR's published head need a clear
    # overlap check; paths the PR already changes are its own scope (merge order handles shared paths).
    local _np=("${changed_paths[@]}") _rb
    if [ -n "$_p" ]; then
      _rb=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
      if git rev-parse -q --verify "origin/$_rb" > /dev/null; then
        mapfile -t _np < <(comm -23 <(printf '%s\n' "${changed_paths[@]}" | sort -u) <(git diff --name-only "$base" "origin/$_rb" 2>/dev/null | sort -u))
      fi
    fi
    if [ "${#_np[@]}" -gt 0 ]; then
      local path_args; printf -v path_args '%q ' "${_np[@]}"
      gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task \"$task\" $self_pr $path_args"
    fi
  fi
  # Leave the checkout exactly at HEAD (ignored files such as node_modules stay).
  git reset -q --hard HEAD; git clean -qfd -e .autopilot
  find . -name __pycache__ -type d -not -path './node_modules/*' -prune -exec rm -rf {} +
  return $rc
}

# Lesson 234 (plan v47/v48 heavy_gate_record): every passed local gate is recorded as
# <utc> <head sha> <branch> <sha256 of gate.log> <mode heavy|light> in baloot-state/heavy-gate-pass.tsv (EXT completion evidence).
record_gate_pass() {
  python3 "$D/sup/record-gate-pass.py" --state "$S" --head "$(git rev-parse HEAD)" \
    --branch "$(git rev-parse --abbrev-ref HEAD)" --log "$W/gate.log" --mode "${LAST_GATE_MODE:-heavy}" || return 1
  LAST_GATE_MODE=
}

gate_and_fix() { # after the commit, before the push: 0 = gate passes, possibly after one Codex fix round
  # Supervisor 2026-10-29 (root fix): Codex repeatedly forgot to regenerate the package manifest / README counts / code map
  # after its last edit (#1729, #1733 x2), failing the gate on generated files alone. Regenerate them mechanically first.
  if declare -F regen_generated > /dev/null && regen_generated; then
    git diff --cached --quiet || git commit -q -m "chore: regenerate generated artifacts (autopilot)"
  fi
  local_gate && { log "local CI gate passed"; record_gate_pass || return 1; return 0; }
  log "local CI gate failed ($(grep -c '^### FAILED' "$W/gate.log") checks); Codex fixing"
  gate_failures "$W/gate.log" | tail -400 > .autopilot/local-gate.log
  printf '%s\n' \
    "The local CI gate failed on your commit. These are the same commands as the GitHub CI jobs that need no database." \
    "Output: .autopilot/local-gate.log (each failing command is marked \"### FAILED: <command>\")." \
    "Read AGENTS.md and run its Git checks. Fix the ROOT cause of every failure properly: never skip or disable tests," \
    "never weaken checks, lint rules, types or assertions. Re-run each failing command to prove it passes, then commit." \
    "Never create an evidence/admission file in the repository for a gate repair; record LIBRARY_ADMISSION and the repair note in the PR body." \
    "After all edits: git add -A; if you changed packages/game-protocol/src run npm run generate:game-protocol; git add -A; re-run python3 /home/khalid/work/codex-tasks/devtools/gate.py \"\$PWD\" --base origin/main LAST." \
    "Do not push." > "$W/gate-fix.md"
  codex_run "$W/repo" "$W/gate-fix.md" "$W/gate-fix.out"
  if [ -n "$(git diff --name-only --diff-filter=U)" ] || [ -e "$(git rev-parse --git-dir)/MERGE_HEAD" ]; then git merge --abort 2>/dev/null; fi
  git add -A; git diff --cached --quiet || git commit -q -m "fix: local CI gate findings (autopilot)" || git reset -q --hard HEAD
  local_gate && { log "local CI gate passed after fix"; record_gate_pass || return 1; return 0; }
  return 1
}

gate_failed() { # pr: pushed but the local gate still fails -> back to needs-fix with the gate output as evidence
  local pr=$1
  { echo "# Why PR #$pr left the queue (checks: local CI gate, $(date -u +%FT%TZ))"
    echo "The local CI gate (GitHub CI commands that need no database) still fails after one fix round:"
    gate_failures "$W/gate.log" | head -300; } > "$S/evidence-$pr.md"
  # Lesson 196 (#1712, 998 lines: "pr-size: split required" sent it into fix rounds that cannot split a PR): a size failure is
  # never a fix-round problem. It goes straight to the split checkpoint (owner rule, lesson 132) with the size report as evidence.
  if grep -q '^### FAILED: pr-size' "$W/gate.log" 2>/dev/null; then
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:escalated > /dev/null
    echo "$pr split-checkpoint pr-size: SPLIT (owner rule lesson 132; size gate, lesson 196) $S/evidence-$pr.md" > "$S/ESCALATE-$pr"; mirror_esc "$pr" 2>/dev/null
    log "PR #$pr exceeds the PR size limit; escalated for a split (lesson 196)"; return
  fi
  gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null
  log "PR #$pr local CI gate still failing; back to needs-fix"
}

# Owner 2026-11-02 ~19:30Z: «ما يصير أكثر من فحص بنفس الوقت». Only ONE local CI gate may run at a time across all prep slots:
# local_gate() is wrapped with a machine-wide lock; other slots wait (logged) instead of running tsc/eslint/vitest in parallel.
eval "$(declare -f local_gate | sed '1s/^local_gate/_local_gate_unlocked/')"
local_gate() { # owner 2026-11-02 ~21:55Z: TWO heavy checks at a time (slots .gate.lock and .gate.lock.2)
  local rc t0=$SECONDS l got= waited=0
  # Owner exception (#1527 c6699296350): a PR with baloot-state/github-ci-only-<N> runs only light local
  # checks; heavy lanes are judged by GitHub CI after push. No heavy-check slot is taken.
  local _cp=${pr:-${fixpr:-${adopt:-}}} _cb _tm _ciot=0
  # Owner 2026-11-08 («الا يشمله دامه ياثر على 1558»): the exception also covers a #1558-split TASK before its PR exists:
  # baloot-state/github-ci-only-task-<TASK_CODE> applies when this run's task packet ($W/task.md) declares that TASK_CODE.
  for _tm in /home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-task-*; do
    # deep review 2026-11-08: exact match on the packet's FIRST TASK_CODE line (a substring matched other tasks and skipped their gate)
    [ -e "$_tm" ] && [ -f "${W:-/nonexistent}/task.md" ] && grep -m1 -oE '^TASK_CODE: *[A-Za-z0-9._-]+' "$W/task.md" | sed 's/^TASK_CODE: *//' \
      | grep -qxF "${_tm##*github-ci-only-task-}" && { _ciot=1; _cp=${_cp:-task-${_tm##*github-ci-only-task-}}; }
  done
  # Lesson 110: numeric PRs get their light-gate marker from the ONE sync (sup/light-gate-sync.sh), whatever path is running.
  [[ "$_cp" =~ ^[0-9]+$ ]] && bash /home/khalid/work/baloot-autopilot3/sup/light-gate-sync.sh
  if [ -n "$_cp" ] && { [ "$_ciot" = 1 ] || [ -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ]; }; then
    _cb=$(git merge-base origin/main HEAD)
    { echo "### light gate (owner exception #1527 c6699296350: heavy lanes on GitHub CI)"; git diff --check "$_cb" HEAD; } > "$W/gate.log" 2>&1
    # Lesson 99: the light gate keeps the PR size rule (lesson 98); #1688 (10 workflows, 1,064 lines) passed the light gate without it.
    if ! python3 -B /home/khalid/work/baloot-autopilot3/pr-size.py "$_cb" >> "$W/gate.log" 2>&1; then
      echo "### FAILED: pr-size" >> "$W/gate.log"; log "PR #$_cp light gate failed (pr-size: split required)"; return 1
    fi
    # Lesson 124 (#1691 passed the light gate, then GitHub "Ready workflow contracts :: Test S17a PostgreSQL workflow contract" failed):
    # the light gate skips HEAVY lanes only. Every fast contract test that pins a file this PR changes runs here: node tests under
    # scripts/ and apps/api *.ci.spec.ts files that name a changed .github/workflows file or a changed script (git grep, the same rule
    # as lesson 116), plus the tests the PR itself changes. Bounded to 60 files, 15 min.
    local _pin=() _f _spec=()
    mapfile -t _pin < <(gate_pinned_tests "$_cb")
    if [ "${#_pin[@]}" -gt 0 ]; then
      for _f in "${_pin[@]}"; do case "$_f" in apps/api/*) _spec+=("${_f#apps/api/}") ;; esac; done
      local _nt=(); for _f in "${_pin[@]}"; do case "$_f" in scripts/*) _nt+=("$_f") ;; esac; done
      echo "### light gate: pinned contract tests (${#_pin[@]}): ${_pin[*]}" >> "$W/gate.log"
      # Lesson 127 (#1691: the pinned set included ci-parity lifecycle tests that also fail on main, e.g. "stab-001a-qualification did not
      # run" without real PostgreSQL lanes): each pinned file runs alone; a file that fails is re-run on the merge-base. Failing there too =
      # pre-existing (logged, not the PR's); failing only on the PR head = the PR's failure.
      local _bad=() _pre=()
      for _f in "${_nt[@]}"; do
        if timeout 300 node --test --test-reporter=tap "$_f" > "$W/pin-head.tap" 2>&1; then
          cat "$W/pin-head.tap" >> "$W/gate.log"; continue
        fi
        cat "$W/pin-head.tap" >> "$W/gate.log"
        if gate_pinned_on_base "$_cb" "$_f" "$W/pin-head.tap"; then _pre+=("$_f"); else _bad+=("$_f"); fi
      done
      [ "${#_pre[@]}" -gt 0 ] && { echo "#   (lesson 299) PRE-EXISTING on base ${_cb:0:8} (not this PR): ${_pre[*]}" >> "$W/gate.log"; log "PR #$_cp light gate: pinned tests also failing on base: ${_pre[*]}"; }
      if [ "${#_bad[@]}" -gt 0 ]; then
        echo "### FAILED: node --test ${_bad[*]} (pass on base ${_cb:0:8}, fail on this head)" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract tests: ${_bad[*]})"; return 1
      fi
      if [ "${#_spec[@]}" -gt 0 ] && ! timeout 900 npm --prefix apps/api exec vitest -- run "${_spec[@]}" >> "$W/gate.log" 2>&1; then
        echo "### FAILED: vitest ${_spec[*]}" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract specs)"; return 1
      fi
    fi
    if git diff --check "$_cb" HEAD >/dev/null 2>&1; then log "PR #$_cp light gate passed; heavy checks left to GitHub CI (owner exception)"; LAST_GATE_MODE=light; return 0; fi
    echo "### FAILED: git diff --check" >> "$W/gate.log"; log "PR #$_cp light gate failed (git diff --check)"; return 1
  fi
  while :; do
    # Lesson 75 item 3: ONE heavy gate per host by default (two competing gates both hit the 2400 s timeout). BALOOT_HEAVY_LOCKS=2 restores two.
    for l in /home/khalid/work/baloot-autopilot3/.gate.lock $([ "${BALOOT_HEAVY_LOCKS:-1}" -ge 2 ] && echo /home/khalid/work/baloot-autopilot3/.gate.lock.2); do
      exec 6>"$l"; if flock -n 6; then got=$l; break 2; fi; exec 6>&-
    done
    [ "$waited" = 0 ] && log "local gate queued: heavy-check slot busy (${BALOOT_HEAVY_LOCKS:-1} at a time)"
    waited=1
    if [ $((SECONDS - t0)) -ge 5400 ]; then
      { echo "### local gate lock"; echo "waited 90 min for a heavy-check slot; not a code failure"; echo "### FAILED: gate lock timeout"; } > "$W/gate.log"
      log "local gate lock wait timed out after 90 min"; return 1
    fi
    sleep 5
  done
  [ "$waited" = 1 ] && log "local gate started after waiting $((SECONDS - t0))s for a heavy-check slot"
  _local_gate_unlocked "$@"; rc=$?
  flock -u 6; exec 6>&-
  return $rc
}

# Owner 2026-11-02 ~20:35Z: short gate summary for agents + no Codex fix round for infrastructure-only failures.
. /home/khalid/work/baloot-autopilot3/gate-summary.sh

