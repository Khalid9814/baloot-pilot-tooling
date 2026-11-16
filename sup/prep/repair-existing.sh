if [ -n "$fixpr" ]; then
  cnt=$(repair_count_current "$fixpr") || exit 1
  # Owner 2026-11-08 (CI cost, baloot-ci-cost.md step 6): escalate after 3 rounds, not 4 (the escalated label holds the PR).
  # Supervisor 2026-11-08 (root fix, #1675 escalated 11:05 although guidance v2 was written 10:52): a guidance file is renamed to
  # guidance-used-* after one round, so the next round escalated. Guidance written in the last 3 hours still counts as active
  # supervision (standing_guidance re-injects it); escalate only when there is none.
  _gfresh=$(find "$S" -maxdepth 1 \( -name "guidance-$fixpr.md" -o -name "guidance-used-$fixpr-*.md" \) -mmin -180 2>/dev/null | head -1)
  br=$(gh pr view "$fixpr" -R "$R" --json headRefName --jq .headRefName)
  git fetch -q origin "$br" main && git checkout -q -B "$br" "origin/$br" || bail "fix #$fixpr fetch/checkout failed"
  FIX_REPO=$PWD
  FIX_START_HEAD=$(git rev-parse HEAD) || bail "cannot bind existing repair baseline"
  setup_tree || bail "selected tree setup failed"
  if [ -s "$S/pending-squash-$fixpr.json" ]; then
    resume_squash; _resume=$?
    [ "$_resume" = 1 ] || { log "pending squash recovery rc=$_resume; no new writer"; exit 0; }
  fi
  if [ "${EVIDENCE_RETIRED:-0}" = 1 ]; then nochange_regate "$fixpr"; exit 0; fi

  # Lesson 169 (#1683 rounds 6-8 "no change"): a commit-trailer failure in PUBLISHED commits can only be fixed by rewriting history,
  # which is not authorized, so fix rounds are futile. Detect it before Codex runs and escalate for a clean-history replacement PR.
  _trl=$(python3 /home/khalid/work/codex-tasks/devtools/gate.py commit-trailers . --head "origin/$br" 2>&1)
  if printf '%s\n' "$_trl" | grep -qE '^FAIL commit-trailers: [0-9a-f]{40}:'; then  # only real per-commit failures, never identity/config errors
    task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:needs-fix --add-label autopilot:hold > /dev/null
    { echo "# Why PR #$fixpr needs the supervisor (published commits fail commit-trailers; history rewrite not authorized, $(date -u +%FT%TZ))"; printf '%s\n' "$_trl" | tail -40; } > "$S/repair-notes-$fixpr.md"
    echo "$fixpr published-trailers: REPLACE with a clean-history PR (lesson 169) $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
    wake_sup "esc-$fixpr" "PR #$fixpr: published commits fail commit-trailers; queue a clean-history replacement (lesson 169). Evidence: baloot-state/repair-notes-$fixpr.md"
    log "PR #$fixpr: published commits fail commit-trailers; held and escalated for a clean-history replacement (lesson 169)"; exit 0
  fi
  cp "$S/evidence-$fixpr.md" .autopilot/fix-evidence.md || exit 1
  rm -f .autopilot/repair-notes.md
  [ ! -s "$S/repair-notes-$fixpr.md" ] || cp "$S/repair-notes-$fixpr.md" .autopilot/repair-notes.md
  # Central attempt receipts consume exact delivered content; do not rename policy as a grant.
  standing_guidance "$fixpr" .autopilot/supervisor-guidance.md || true
  # Supervisor 2026-11-08 (root fix, #1675 rounds 2-5 at medium left the same four P1 open and round 5 gave up): a PR that already
  # used 3+ fix rounds, or that carries a supervisor guidance file, is fixed at high effort. Conflict-only rounds stay medium (below).
  { [ "${cnt:-0}" -ge 3 ] || [ -n "${_gfresh:-}" ]; } && EFFORT=high  # deep review: guidance file is renamed before this line
  head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts' && EFFORT=medium
  [ -s "$S/nochange-real-$fixpr" ] && EFFORT=high  # lesson 92
  # Lesson 72 (owner 2026-11-09: CI cost very high): a PR being fixed must be a DRAFT, or every fix push runs all heavy lanes on
  # GitHub (#1659 stayed ready: 53 runs/day). Only the merge slot marks a PR ready, at its turn.
  # Supervisor 2026-11-08 (root fix: 64 no-change rounds; agents stopped for a missing task packet / SAFETY_CHECK on an EXISTING PR):
  # the same-task repair packet is reconstructed from the PR itself (AGENTS "Repair Cycles": same ISSUE/TASK, same EXPECTED_FILES).
  _pb=$(gh pr view "$fixpr" -R "$R" --json body,title --jq '.title + "\n" + .body' 2>/dev/null)
  _tc=$(printf '%s\n' "$_pb" | grep -m1 -oE 'TASK_CODE:? *`?[A-Za-z0-9._-]+' | sed -E 's/TASK_CODE:? *`?//')
  repair_expected_files "$fixpr" > "$W/repair-scope.md" || {
    fix_escalate SCOPE_UPDATE_REQUIRED "Repair scope refused: need a valid chained owner-scope-$fixpr grant; guidance prose grants no authority."
    exit 0
  }
  _scope_added=''
  if [ -e "$S/packet-amendment-$fixpr.json" ] || [ -L "$S/packet-amendment-$fixpr.json" ]; then
    _scope_added=$(python3 "$D/sup/packet_amendment.py" "$S" "$W/repo" "$fixpr" "$S/plan-packets/${_tc}.md") || bail "scope amendment unverified"
  fi
  { echo "# Same-task repair packet for PR #$fixpr (issued by the autopilot supervisor; AGENTS Repair Cycles)"
    echo "ISSUE_NUMBER: as recorded in the PR body (default 1527)"
    echo "TASK_CODE: ${_tc:-PR-$fixpr}"
    echo "TASK_TITLE: $(printf '%s\n' "$_pb" | head -1)"
    echo "BASE_BRANCH: main"; echo "WORK_BRANCH: $br"
    cat "$W/repair-scope.md"
    echo "SCOPE_AUTHORITY: PR changed files plus verified chained owner scope grants and exact packet scope amendments; supervisor-guidance.md prose cannot add paths."
    echo "SAFETY_CHECK: no change outside EXPECTED_FILES; no runtime/rules/migration/workflow/package change unless already in EXPECTED_FILES;"
    echo "  server authority, hidden information, stateVersion, timers and rules_version behaviour unchanged; no test skipped/weakened;"
    echo "  git diff --check clean. VERIFICATION: the failing check(s) in fix-evidence.md, re-run locally, plus the focused tests of changed files."
    echo "COMMIT MESSAGE: fix: <what> (#$fixpr). PR: same PR, keep draft. MERGE POLICY: standing authorization via the merge gate."
    echo "README_IMPACT: as in the PR body (NONE unless the PR changes a README-facing fact)."
    echo "OVERLAP: paths this PR ALREADY changes are its own scope; another open PR touching the same path is coordinated by the merge"
    echo "  order (registered stacks), not a blocker for this repair. Only a NEW path needs a clear overlap check."; } > .autopilot/task-packet.md
  if [ -n "${_scope_added:-}" ]; then
    python3 - .autopilot/task-packet.md "$_scope_added" <<'SCOPE_ADDITIONS'
from pathlib import Path
import json, re, sys
p=Path(sys.argv[1]);text=p.read_text()
match=re.search(r'^EXPECTED_FILES: (\[.*\])$',text,re.M)
if match is None:raise SystemExit('repair scope JSON missing')
paths=json.loads(match[1])
text=text[:match.start()]+ 'EXPECTED_FILES: '+json.dumps(sorted(set(paths)|set(sys.argv[2].splitlines())))+text[match.end():]
p.write_text(text)
SCOPE_ADDITIONS
  fi
  INTEGRATION_SCOPE=$(python3 -c 'import json,sys;sys.path.insert(0,sys.argv[1]);from nochange_preflight import packet_paths;print(json.dumps(packet_paths(open(sys.argv[2]).read())))' "$D/sup" .autopilot/task-packet.md) || exit 1
  cp .autopilot/task-packet.md "$W/author-packet.md"
  if [ -n "${WRITER_RECOVERY:-}" ]; then
    writer_verification_restore; _restore=$?
    case "$_restore" in 0) ;; 2) exit 0 ;; *) fix_escalate RECOVERY_REFUSED 'Retained writer repair failed current scope, admission or ancestry checks.'; exit 0 ;; esac
  fi
  if [ "${WRITER_RECOVERY_FAILED:-0}" != 1 ]; then
    nochange_prelaunch "$fixpr" "$br"; _prelaunch_rc=$?
    case "$_prelaunch_rc" in 0) ;; 2) nochange_regate "$fixpr"; exit 0 ;; *) exit 0 ;; esac
  fi
  if [ -n "${_infra_only:-}" ]; then log "re-gating PR #$fixpr (infrastructure-only evidence; not a fix round, still $cnt rounds) in $W"; else log "fixing PR #$fixpr (round $((cnt + 1)), effort ${EFFORT:-medium}) in $W"; fi  # lesson 165: the log must not count re-gates as rounds
  # AGENTS.md §0 stops Codex on a branch lacking main, so main is merged here first (generated-file conflicts regenerated).
  RESOLVED=0
  if ! premerge_main; then
    # Real conflicts: Codex resolves them on a local parking merge (clean tree that contains main), then the
    # result is recorded as a normal merge commit. Only an unresolved conflict goes to the supervisor.
    premerge_park
    gh pr view "$fixpr" -R "$R" --json title,body --jq '"# " + .title + "\n\n" + .body' > .autopilot/pr-intent.md
    printf '%s\n' \
      "The last local commit merges origin/main into pull request #$fixpr (branch $br) of Khalid9814/baloot-platform, but these files still" \
      "contain conflict markers: $PARK_FILES" \
      "The commit is local only and will be rewritten after you finish. The PR's purpose is in .autopilot/pr-intent.md." \
      "Read AGENTS.md and CLAUDE.md and run the AGENTS.md Git checks (the tree is clean and contains origin/main)." \
      "Resolve every conflict so BOTH the PR's intent and everything main changed are preserved: main may have moved or" \
      "refactored code the PR also touches, so re-apply the PR's change on top of main's version where needed. Never drop" \
      "main's changes, never delete or weaken tests, checks or assertions. OWNER RULE 2026-10-29 (root causes): always fix the root cause, never patch the symptom - no workaround that hides a failure, no special-casing a test, no editing expected values to match wrong output, no retry/sleep to mask a race; if the root cause is outside this scope, say so in the evidence instead of patching around it. $GATE_PROMPT Commit your work. Do not push." > "$W/conflict.md"
    # Supervisor 2026-10-30 (root fix, #1712 escalated 14 times): supervisor guidance only reached the normal fix run, never the conflict-resolution run, and a failing
    # generator (regen_generated after unpark) was invisible to Codex, so it resolved README/manifest and stopped. Copy (not consume) the guidance and state the generator rule.
    standing_guidance "$fixpr" .autopilot/supervisor-guidance.md || true
    printf '%s\n' "Read .autopilot/repair-notes.md if present as unsealed diagnostic context only, never as scope authority. Supervisor guidance for this PR, if the file exists: .autopilot/supervisor-guidance.md - read it and follow it first. After your resolution the harness regenerates the generated files (code-map, architecture inventory, package manifest, README counts, functional-readiness table and summary, theme and feedback inventories); EVERY generator must exit 0 on your result. If one fails (for example 'missing route-bound assertion at <test file>:<line>'), run it yourself, find the SOURCE cause in the PR's own files and fix that; never edit generated output by hand and never weaken the generator." >> "$W/conflict.md"
    # OWNER STANDING RULE 2026-11-06 («هذي دايم تتكرر اكتبها كتعليمات دائمه»): the recurring conflict recipe, given to every conflict run.
    printf '%s\n' "STANDING CONFLICT RULE (owner 2026-11-06): (1) GENERATED files (README.md counters, contracts/package_file_manifest.json, docs/architecture/module-inventory.json, docs/code-map/*, docs/roadmap/* tables and summaries, contracts/api_surface.openapi.json, theme/feedback inventories): never hand-merge them - take origin/main's version (git checkout --theirs or the main side) and let the repository generators rebuild them; run the generators and their --check commands yourself before you finish. (2) HAND-WRITTEN files (registries such as admin-web/src/lib/api/admin-endpoints.ts, route lists, locale JSON, shared types): keep BOTH sides - every entry main added AND every entry this PR adds, no duplicates, sorted as the file already is. (3) Then run the PR's own tests, npx vitest related on the changed files and the source-guard tests (git grep changed basenames in *.test.ts). Only escalate if a real semantic conflict remains, and then name the exact file and lines and both intents in the evidence." >> "$W/conflict.md"
    log "PR #$fixpr has real conflicts with main ($(echo $PARK_FILES | wc -w) files${REGEN_ERR:+; regeneration error: ${REGEN_ERR:0:200}}); Codex resolving"
    # Supervisor 2026-11-08 (root fix, ESCALATE-1665: the conflict resolver stopped on overlapcheck for package.json, a path its OWN PR
    # already changes): resolving conflicts in the PR's own files is the same-task repair; an overlap with another open PR on those files
    # is coordinated by merge order and is not a blocker here.
    printf '%s\n' "SCOPE FOR THIS RESOLUTION: the conflicted files are already part of this PR (its own scope; same-task repair packet = AGENTS Repair Cycles). Another open PR touching the same file is NOT a blocker: do not stop on overlapcheck for these files; resolve, keep both sides' intent, and run the focused checks. Only a NEW path outside the PR needs a clear overlap check." >> "$W/conflict.md"
    setup_tree || bail "integrated tree setup failed"
    REPAIR_TREE=$(nochange_snapshot_tree) || bail "cannot capture pre-writer tree"
    EFFORT=high ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/conflict.md" "$W/conflict.out"
    if ! unpark "$br"; then
      { echo "# Why PR #$fixpr needs the supervisor (Codex could not resolve the conflicts with main, $(date -u +%FT%TZ))"
        echo "$PREMERGE_CONFLICTS"; echo "Regeneration error (if any): ${REGEN_ERR:-none}"; echo "Conflicted files: $PARK_FILES"; echo; tail -60 "$W/conflict.out" 2>/dev/null; } > "$S/repair-notes-$fixpr.md"
      task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
      echo "$fixpr conflicts $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
      wake_sup "esc-$fixpr" "PR #$fixpr ESCALATED (conflicts) on ${BALOOT_HOST:-khalidWorks}. Evidence: baloot-state/repair-notes-$fixpr.md; handle ESCALATE-$fixpr."
      log "PR #$fixpr: Codex could not resolve the conflicts; escalated to supervisor"; exit 0
    fi
    RESOLVED=1; log "PR #$fixpr conflicts with main resolved by Codex"
  fi
  if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(conflicts'; then
    gate=0; [ "$RESOLVED" = 1 ] && { prep_gate_and_fix; gate=$?; }
    [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
    if pe=$(gpush -q origin "HEAD:$br" 2>&1); then
      [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
      log "PR #$fixpr merged with main; pre-reviewing"; mark_prepared "$fixpr"; exit 0
    fi
    log "push failed for #$fixpr: $(printf '%s' "$pe" | sed 's/\x1b\[[0-9;]*m//g' | tr '\n' ' ' | head -c 400)"
    # Lesson 50 (#1672: round 4 fixed the finding but the push died in a network outage; the lost round still counted and the PR
    # escalated): a round whose push failed for a NETWORK reason (after gpush's retries) is not counted toward escalation.
    printf '%s' "$pe" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' \
      && { log "PR #$fixpr: push lost to a network error; central attempt remains charged pending custody recovery"; }
    if printf '%s' "$pe" | grep -q 'lefthook'; then
      # Supervisor 2026-10-30 (root fix, #1763 looped 4 times): the clean merge of main fails the repository pre-push hook (typecheck/lint of the merged tree).
      # Silently dropping the label made the next slot repeat the same push forever; the hook output is the failure Codex must fix now.
      { echo "# The merge of origin/main into this PR (local merge commit already on HEAD) fails the repository pre-push hook, $(date -u +%FT%TZ)"
        echo "Fix the code so the merged tree passes the hook (main changed APIs or types this PR depends on). Do not skip or weaken the hook or any check."; echo
        printf '%s\n' "$pe" | sed 's/\x1b\[[0-9;]*m//g' | tail -80; } > "$S/repair-notes-$fixpr.md"
      log "PR #$fixpr: merged tree fails the pre-push hook; Codex fixing it"
    else
      task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0
    fi
  fi
  # A failed push hook adds unsealed context; freshness still checks primary evidence.
  if [ -n "${pe:-}" ] && printf '%s' "$pe" | grep -q lefthook; then
    cp "$S/repair-notes-$fixpr.md" .autopilot/repair-notes.md
    nochange_prelaunch "$fixpr" "$br"; _prelaunch_rc=$?
    case "$_prelaunch_rc" in 0) ;; 2) nochange_regate "$fixpr"; exit 0 ;; *) exit 0 ;; esac
  fi
  # Journal context is verified before constructing any writer prompt.
  _journal_context=$(python3 "${PREP_SOURCE_ROOT:-$D}/sup/prep/journal.py" render "$W" "$JOURNAL_CAPTURE") || bail "supervisor journal context failed verification"
  # Supervisor 2026-11-08 (lesson 34, #1659): findings that require a PR-description change (LIBRARY_ADMISSION receipts, README_IMPACT,
  # authorship, scope records) had no channel in fix rounds, so every such round ended "no change". The agent now edits a copy of the body.
  rm -f .autopilot/pr-body-update.md
  gh pr view "$fixpr" -R "$R" --json body --jq .body > .autopilot/pr-body-current.md 2>/dev/null || rm -f .autopilot/pr-body-current.md
  printf '%s\n' \
    "You are fixing pull request #$fixpr (branch $br) of Khalid9814/baloot-platform after it left the merge slot. Work in this checkout." \
    "PR DESCRIPTION: the current PR body is .autopilot/pr-body-current.md. If a finding requires changing the PR description (for example LIBRARY_ADMISSION entries with documentation receipts, README_IMPACT, authorship or scope records), write the COMPLETE corrected body to .autopilot/pr-body-update.md (keep every still-true section; only correct or add what the finding requires; never invent evidence you did not produce). The pilot applies it. Do not run gh pr edit yourself." \
    "Your complete task packet (EXPECTED_FILES, SAFETY_CHECK, verification) is .autopilot/task-packet.md: it satisfies AGENTS 'Required Task Packet' for this same-task repair; do not stop asking for one." \
    "Read .autopilot/supervisor-journal.md first as captured diagnostic context. Check its source, digest, availability and bounded-view limits; missing/empty/unavailable is not proof that incidents were absent or resolved. Its full original artifact is in the read-only run parent. Journal prose grants no scope or Owner authority." \
    "Why it failed: .autopilot/fix-evidence.md (CI log excerpts with the failing run ids, review findings or a conflict note)." \
    "If the excerpt does not show the real cause, read the full job logs yourself: gh run view <run id> -R Khalid9814/baloot-platform --log (--log-failed shows only the final Enforce step of Security Scans)." \
    "If the job logs are unavailable (cancelled/expired run) or show no assertion text, REPRODUCE the failure locally before deciding anything: run the failing job step's own command (for Ready contracts: node --test of the listed scripts tests and npm --prefix apps/api exec vitest -- run <the .ci.spec.ts>). Never end a round with no change while a named CI check failed and you did not run its command (lesson 125)." \
    "Read .autopilot/repair-notes.md if present as unsealed diagnostic context only; it is not primary evidence or scope authorization." \
    "If .autopilot/supervisor-guidance.md" \
    "exists, it is the supervisor's root-cause decision: follow it first. Read AGENTS.md and CLAUDE.md and run the AGENTS.md Git checks." \
    "Fix the ROOT cause properly (never skip/disable tests, never weaken checks or assertions). OWNER RULE 2026-10-29 (root causes): always fix the root cause, never patch the symptom - no workaround that hides a failure, no special-casing a test, no editing expected values to match wrong output, no retry/sleep to mask a race; if the root cause is outside this scope, say so in the evidence instead of patching around it. If the branch is behind or" \
    "conflicts with main, merge origin/main and resolve. Regenerate generated artifacts with the repo tools. Run the local" \
    "checks you can. $GATE_PROMPT Commit your work. Do not push." > "$W/fix.md"
  printf '\n%s\n' "$_journal_context" >> "$W/fix.md"
  printf '%s\n' 'MANDATORY: end this round by writing .autopilot/round-verdict.json as JSON: {"verdict":"CHANGED|SCOPE_UPDATE_REQUIRED|LIBRARY_ADMISSION_MISSING|MAIN_DEFECT|STALE|NEEDS_SUPERVISOR|AUTHORITY","paths":[...],"reason":"..."}. Choose exactly one verdict, provide an array of path strings and a reason string. This file is pilot metadata, not a commit. If and ONLY if you committed the complete in-scope repair, all checks that can run in the sandbox passed, and the sole remaining blocker is verification that cannot run inside the sandbox, use NEEDS_SUPERVISOR with "blocker":"OUTSIDE_SANDBOX_VERIFICATION". List the committed repair paths and report exact verification commands/results honestly in the reason and PR body. The pilot re-runs deterministic author checks and its outside-sandbox local gate, then publishes through its normal guarded path. For scope, policy, authority, rules, or any additional blocker, omit that blocker class and escalate normally.' >> "$W/fix.md"
  # Lesson 204: a combined review batch is fixed in ONE round.
  grep -q '^## COMBINED REVIEW BATCH' .autopilot/fix-evidence.md 2>/dev/null && printf '%s\n' "COMBINED REVIEW BATCH: .autopilot/fix-evidence.md holds the findings of EVERY reviewer of the same head (pre-review, Luna, cloud auto-review, Codex bot threads). Fix ALL findings below in this round, every section, not only the first one; answer a finding you show is wrong with the evidence instead." >> "$W/fix.md"
  if [ -n "${SELFTRIAGE:-}" ]; then
    EFFORT=high
    { echo; echo "SELF-TRIAGE ROUND (lesson 91): this PR has failed $cnt fix rounds. BEFORE changing code, write .autopilot/self-triage.md:"
      echo "for each earlier failure (fix-evidence.md, supervisor-guidance.md, the PR review threads and the CI history) give the failing check, the"
      echo "cause class (code defect / test expectation / environment-infra / missing scope / contradictory finding / owner game-rule decision)"
      echo "and why the previous fix did not hold. Then fix the ROOT cause in this round. If the root cause needs an owner decision, a path outside"
      echo "EXPECTED_FILES, or contradicts a supervisor ruling, write a line starting 'NEEDS SUPERVISOR:' with the exact reason and change nothing."; } >> "$W/fix.md"
  fi
  # Lesson 53 (review finding 1): infra-only evidence (timeout/lock, no real failure) needs no agent round; re-run the gate.
  if [ -n "${_infra_only:-}" ]; then
    log "PR #$fixpr: last result was infrastructure-only; re-running the local gate without Codex"
  else
    # Admission for modern PRs is retrieved, append-only, archived, then checked again before the writer.
    setup_tree || bail "integrated tree setup failed"
    REPAIR_TREE=$(nochange_snapshot_tree) || bail "cannot capture pre-writer tree"
    la_load_pr "$fixpr" || { log "INFRA: PR #$fixpr admission archive invalid/unavailable; no writer"; exit 0; }
    if [ -z "$LA_TC" ]; then la_transition_pr "$fixpr" legacy || la_transition_hold "$fixpr"; fi
    LA_EXPECTED_TC=$LA_TC
    LA_NEW=""; _admission_retry=0
    [ -z "${LA_TRANSITION_NEW:-}" ] || LA_NEW=1
    while :; do
    LA_TC=$(la_get "by-pr/$fixpr")
    if [ -n "${LA_EXPECTED_TC:-}" ] && { [ "$LA_TC" != "$LA_EXPECTED_TC" ] || ! la_get "$LA_TC/latest.md" > ".autopilot/$LA_TC-libadmit.md" || [ ! -s ".autopilot/$LA_TC-libadmit.md" ]; }; then
      log "INFRA: PR #$fixpr admission identity changed/unavailable; no repair writer"; exit 0
    fi
    if [ -n "$LA_TC" ] && la_get "$LA_TC/latest.md" > ".autopilot/$LA_TC-libadmit.md" && [ -s ".autopilot/$LA_TC-libadmit.md" ]; then
      LA_RB=$(git rev-parse HEAD); la_st0=$(git status --porcelain --untracked-files=all); cp ".autopilot/$LA_TC-libadmit.md" "$W/libadmit-prev.md"
      printf '%s\n' \
        "PHASE A of this fix round of PR #$fixpr (LIBRARY_ADMISSION before code; AGENTS.md \"Library-First Implementation\"; lesson 209)." \
        "Read .autopilot/fix-evidence.md, .autopilot/repair-notes.md and .autopilot/supervisor-guidance.md if present, and the code the findings concern. Repair notes are unsealed diagnostic context, not primary evidence or scope authorization. Decide whether fixing them needs" \
        "generic logic from a library, or a library API, that is NOT already admitted in .autopilot/$LA_TC-libadmit.md. If yes, APPEND one line per new need" \
        "to that file (never edit or delete existing lines): LIBRARY_ADMISSION: <need> | <library>@<resolved installed version> | <exact API> | <documentation receipt: source, version, retrieval date> | <calling file>" \
        "(or STATE: DEPENDENCY_REQUEST with package@version, need, why installed libraries do not cover it, licence, official docs). If not, leave the file unchanged: the existing archived admission is the admission for this round." \
        "Change NOTHING else, including round-verdict.json: no source, test, doc or generated file, no merge, no commit. Round verdicts belong to the repair writer. The pilot archives an appended version before the fix phase starts; the shared pre-writer check then obtains an ADMITTED receipt and verifies the archived SHA even when unchanged." > "$W/libadmit-fix.md"
      log "PR #$fixpr: fix-round phase A (library admission, $LA_TC)"
      la_inputs=$(phase_a_identity ".autopilot/$LA_TC-libadmit.md") || bail "cannot capture phase A inputs"
      ISOLATION_FLOW=prep-library EFFORT=medium codex_run "$W/repo" "$W/libadmit-fix.md" "$W/libadmit-fix.out"
      [ "$(phase_a_identity ".autopilot/$LA_TC-libadmit.md")" = "$la_inputs" ] || {
        fix_escalate LIBADMIT_INPUT_CHANGED "Phase A changed immutable task/index/source/input bytes; no writer or archive."
        exit 0
      }
      if grep -qE '^STATE: *DEPENDENCY_REQUEST' ".autopilot/$LA_TC-libadmit.md" "$W/libadmit-fix.out"; then
        fix_escalate DEPENDENCY_REQUEST "$(cat ".autopilot/$LA_TC-libadmit.md"; cat "$W/libadmit-fix.out")"
        exit 0
      fi
      la_bad=""
      [ "$(git rev-parse HEAD)" = "$LA_RB" ] || la_bad="phase A moved HEAD (it must not commit)"
      [ "$(git status --porcelain --untracked-files=all)" = "$la_st0" ] || la_bad="${la_bad:+$la_bad; }phase A changed files outside .autopilot/"
      [ -s ".autopilot/$LA_TC-libadmit.md" ] && cmp -s -n "$(stat -c %s "$W/libadmit-prev.md")" "$W/libadmit-prev.md" ".autopilot/$LA_TC-libadmit.md" \
        || la_bad="${la_bad:+$la_bad; }phase A did not keep the admitted entries byte-identical (append-only rule)"
      if [ -z "$la_bad" ] && ! cmp -s "$W/libadmit-prev.md" ".autopilot/$LA_TC-libadmit.md"; then
        if la_archive "$LA_TC" "fix-round-$((cnt + 1))-phaseA" "$fixpr"; then LA_NEW=1; log "PR #$fixpr: appended admission archived ($LA_REL, sha256 ${LA_SHA:0:12})"
        else la_bad="archiving the appended admission on khalidWorks failed"; fi
      fi
      if [ -n "$la_bad" ]; then
        { cat "$S/evidence-$fixpr.md" 2>/dev/null; echo; echo "## Fix-round phase A (LIBRARY_ADMISSION) stopped, $(date -u +%FT%TZ) (lesson 209)"; echo "$la_bad"; git status --porcelain --untracked-files=all | head -40; } > "$S/repair-notes-$fixpr.md.tmp" && mv "$S/repair-notes-$fixpr.md.tmp" "$S/repair-notes-$fixpr.md"
        task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
        echo "$fixpr libadmit-phaseA $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
        log "PR #$fixpr: fix-round phase A failed ($la_bad); no fix code written; escalated"; exit 0
      fi
      cp ".autopilot/$LA_TC-libadmit.md" "$W/libadmit-frozen.md"
      printf '%s\n' "LIBRARY_ADMISSION (lesson 209): .autopilot/$LA_TC-libadmit.md was settled in phase A of this round and archived by the pilot before this fix phase; do NOT edit it now. If the fix needs a library or API that is not admitted there, do not hand-write a substitute: leave that part unchanged and start your final message with 'LIBRARY_ADMISSION_MISSING: <need> | <library>' so the next round admits it first." >> "$W/fix.md"
    fi
    rm -f .autopilot/round-verdict.json "$W/fix.out"
    WRITER_START_HEAD=$(git rev-parse HEAD) || exit 1
    ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
    if [ ! -s "$W/fix.out" ] || ! python3 "$D/sup/launch_accounting.py" --session-ran "$W/fix.out.log" "$CODEX_LOG_OFFSET" "$CODEX_RUN_RC"; then
      log "PR #$fixpr: fix agent did not run (INFRA, not counted)"
      task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0
    fi
    _verdict=$(fix_verdict .autopilot/round-verdict.json)
    if [ -z "$_verdict" ]; then
      fix_escalate INVALID_VERDICT "Mandatory round-verdict.json is missing or invalid. $(cat .autopilot/round-verdict.json 2>/dev/null)"
      exit 0
    fi
    if [ "$_verdict" = CHANGED ] && ! nochange_has_repair "$fixpr" "$br" && \
        { [ ! -s .autopilot/pr-body-update.md ] || cmp -s .autopilot/pr-body-update.md .autopilot/pr-body-current.md; }; then
      fix_escalate CHANGED_WITHOUT_REPAIR "CHANGED requires a substantive repair or a corrected PR body; no publication."
      exit 0
    fi
    _detail=""; [ -n "$_verdict" ] && _detail=$(cat .autopilot/round-verdict.json)
    _legacy=$(grep -E '^\**STATE: *(SCOPE_UPDATE_REQUIRED|DEPENDENCY_REQUEST|BLOCKED|NEEDS_SUPERVISOR|AUTHORITY)|^\*\*SCOPE_UPDATE_REQUIRED:\*\*|^\**LIBRARY_ADMISSION_MISSING:' "$W/fix.out" || true)
    case "$_verdict" in
      OUTSIDE_SANDBOX_VERIFICATION)
        [ -z "$_legacy" ] || { fix_escalate CONTRADICTORY_FINAL_ANSWER "$_legacy"; exit 0; }
        : # Central reservation already charged the substantive writer.
        writer_verification_round; exit 0 ;;
      SCOPE_UPDATE_REQUIRED|NEEDS_SUPERVISOR|AUTHORITY) fix_escalate "$_verdict" "$_detail"; exit 0 ;;
      MAIN_DEFECT|STALE)
        # Writer classifications request verification; they are not proof. STALE
        # requires a typed primary evidence head, which legacy prose cannot supply.
        if [ "$_verdict" != MAIN_DEFECT ] || nochange_has_repair "$fixpr" "$br" || \
            ! nochange_main_defect .autopilot/fix-evidence.md; then
          fix_escalate "unverified $_verdict" "$_detail"
          exit 0
        fi
        if declare -F nochange_verdict_round > /dev/null; then nochange_verdict_round "$fixpr" "$br" "$_verdict"; fi
        grep -qE "^$fixpr nochange-owner( |$)" "$S/ESCALATE-$fixpr" 2>/dev/null && exit 0
        { echo "# PR #$fixpr (checks-infra: $_verdict; re-gate required, $(date -u +%FT%TZ))"; printf '%s\n' "$_detail"; cat "$S/evidence-$fixpr.md" 2>/dev/null; } > "$S/repair-notes-$fixpr.md.tmp"
        mv "$S/repair-notes-$fixpr.md.tmp" "$S/repair-notes-$fixpr.md"
        log "PR #$fixpr: $_verdict (checks-infra); re-gate, not counted"
        task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0 ;;
    esac
    # A legacy final-answer assertion can contradict the structured result;
    # arbitrary command transcripts never classify the task.
    if [ -n "$_legacy" ] && [ "$_verdict" = CHANGED ]; then fix_escalate CONTRADICTORY_FINAL_ANSWER "$_legacy"; exit 0; fi
    _missing=""; [ "$_verdict" = LIBRARY_ADMISSION_MISSING ] && _missing=$_detail
    _first=$(head -1 "$W/fix.out")
    [[ "$_first" =~ ^\**LIBRARY_ADMISSION_MISSING: ]] && _missing=$_first
    if [ -n "$_missing" ]; then
      if [ "$_admission_retry" = 1 ] || [ -z "$LA_TC" ] || [ ! -s "$W/libadmit-frozen.md" ]; then
        fix_escalate DEPENDENCY_REQUEST "$_missing"; exit 0
      fi
      if nochange_has_repair "$fixpr" "$br"; then
        fix_escalate ADMISSION_RETRY_DIRTY "Missing admission after source edits; retain the repair for supervised recovery to the verified baseline."
        exit 0
      fi
      { echo; echo "## PHASE A MUST ADMIT (same-round request)"; printf '%s\n' "$_missing"; } >> "$S/repair-notes-$fixpr.md"
      cp "$S/repair-notes-$fixpr.md" .autopilot/repair-notes.md
      _admission_retry=1
      log "PR #$fixpr: missing library admission; repeating phase A and fix in the same round"
      continue
    fi
    break
    done
    [ -n "$LA_TC" ] && [ -s "$W/libadmit-frozen.md" ] && ! cmp -s "$W/libadmit-frozen.md" ".autopilot/$LA_TC-libadmit.md" && log "WARN: PR #$fixpr fix phase changed the frozen admission artifact (not archived, not published)"
    # Lesson 128 (#1665: the owner-approved sysctl line was in guidance r10 but two rounds fixed only the newest review finding):
    # supervisor requirements are VERIFIED, not hoped for. baloot-state/required-<pr>.txt holds "path<TAB>exact text" lines; after the
    # round each must be present in the working tree. Missing -> one more agent run with the unmet items at the top; still missing ->
    # escalate (never push a round that ignores a supervisor/owner requirement).
    if [ -s "$S/required-$fixpr.txt" ]; then
      _unmet() { while IFS=$'\t' read -r _rp _rt; do [ -n "$_rp" ] || continue; grep -qF -- "$_rt" "$_rp" 2>/dev/null || printf '%s\t%s\n' "$_rp" "$_rt"; done < "$S/required-$fixpr.txt"; }
      _um=$(_unmet)
      if [ -n "$_um" ]; then
        { echo "UNMET SUPERVISOR/OWNER REQUIREMENTS (lesson 128) - apply these EXACTLY now, before anything else, then commit:"; printf '%s\n' "$_um" | sed 's/\t/ must contain: /'; echo; cat "$W/fix.md"; } > "$W/fix-req.md"
        log "PR #$fixpr: round left supervisor requirements unmet; re-running the agent on them (lesson 128)"
        ISOLATION_FLOW=prep-fix codex_run "$W/repo" "$W/fix-req.md" "$W/fix-req.out"
        _um=$(_unmet)
        if [ -n "$_um" ]; then
          task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
          { echo "# PR #$fixpr: supervisor requirements still unmet after a dedicated run (lesson 128)"; printf '%s\n' "$_um"; } > "$S/repair-notes-$fixpr.md"
          echo "$fixpr required-unmet $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
          log "PR #$fixpr: requirements still unmet; escalated"; exit 0
        fi
      fi
    fi
    if [ -n "${SELFTRIAGE:-}" ] && grep -q '^NEEDS SUPERVISOR:' .autopilot/self-triage.md 2>/dev/null; then
      { cat "$S/evidence-$fixpr.md"; echo; echo "## Self-triage (round $((cnt + 1)))"; cat .autopilot/self-triage.md; } > "$S/repair-notes-$fixpr.md.tmp" && mv "$S/repair-notes-$fixpr.md.tmp" "$S/repair-notes-$fixpr.md"
      task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
      echo "$fixpr selftriage $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"
      log "PR #$fixpr: self-triage says NEEDS SUPERVISOR; escalated"
      wake_sup "esc-$fixpr" "PR #$fixpr self-triage NEEDS SUPERVISOR: $(grep -m1 '^NEEDS SUPERVISOR:' .autopilot/self-triage.md | cut -c1-200). Evidence: baloot-state/repair-notes-$fixpr.md"
      exit 0
    fi
  fi
  if [ "${WRITER_RECOVERY_FAILED:-0}" = 1 ] && [ "${_verdict:-}" = CHANGED ]; then
    : # Central reservation already charged the substantive writer.
    writer_verification_round; exit 0
  fi
  bodyupd=""
  if [ -s .autopilot/pr-body-update.md ] && [ -s .autopilot/pr-body-current.md ] && ! cmp -s .autopilot/pr-body-update.md .autopilot/pr-body-current.md; then
    if lease_publish gh pr edit "$fixpr" -R "$R" --body-file .autopilot/pr-body-update.md > /dev/null 2>&1; then
      bodyupd=1; log "PR #$fixpr: PR description updated by the fix round (body-only findings)"
    else
      log "PR #$fixpr: PR description update FAILED (gh pr edit)"
    fi
  fi
  if [ -n "$(git diff --name-only --diff-filter=U)" ] || [ -e "$(git rev-parse --git-dir)/MERGE_HEAD" ]; then git merge --abort 2>/dev/null; fi
  commit_repair "fix: address merge-slot findings for #$fixpr (autopilot)" || exit 0
  if [ -z "${_infra_only:-}" ] && [ -z "${_verdict:-}" ] && ! nochange_has_repair "$fixpr" "$br" && [ -z "$bodyupd" ]; then
    log "NOCHANGE class=UNCLASSIFIED pr=$fixpr round=$((cnt + 1))"
  fi
  # Conflicts caused by main moving are not failures of the PR: they do not count toward escalation.
  # Metadata/gate-only paths never reserve; real writer attempts are centrally charged.
  # A pending squash marker is work by itself: do not take the no-change exit.
  if ! nochange_has_repair "$fixpr" "$br" && [ ! -e "$S/squash-$fixpr" ] && [ -z "$bodyupd" ] && [ -z "${_infra_only:-}" ]; then
    log "PR #$fixpr fix round $((cnt + 1)) produced no change"
    nochange_record_round "$fixpr" "$br"
    [ ! -e "$S/ESCALATE-$fixpr" ] || exit 0
    # Lesson 322 (#1726 rounds 3-4): the fix phase stopped with LIBRARY_ADMISSION_MISSING as instructed, but that statement never
    # reached the next round's phase A (it reads only the evidence), so phase A admitted nothing and the fix stopped again. Carry it
    # into the evidence as an explicit admission request so the next phase A appends it before any code.
    if _lam=$(grep -hE '^\**LIBRARY_ADMISSION_MISSING:' "$W/fix.out" 2>/dev/null | head -3) && [ -n "$_lam" ]; then
      { echo; echo "## PHASE A MUST ADMIT (previous fix round stopped for a missing admission, $(date -u +%FT%TZ); lesson 322)"
        echo "The previous fix phase needed an API that is not in the admission record. Phase A of the next round must APPEND a LIBRARY_ADMISSION line for it (installed library/API only; otherwise STATE: DEPENDENCY_REQUEST):"
        printf '%s\n' "$_lam"; } >> "$S/repair-notes-$fixpr.md"
      log "PR #$fixpr: LIBRARY_ADMISSION_MISSING carried into the evidence for the next phase A (lesson 322)"
    fi
    # A check failure with nothing to fix (transient) goes back to the queue: turning it ready again re-runs the CI.
    # Lesson 92 (owner 2026-11-09 "how did it find nothing?!", #1688): a no-change round is NOT proof of a transient failure.
    # #1688's evidence held "AssertionError ... expected /^on:\n  pull_request:/m" (the PR's own workflow change) and the round
    # re-ran ALL heavy CI on the same head and failed the same way. Re-run CI only when the evidence shows NO test/assertion failure.
    if head -1 "$S/evidence-$fixpr.md" 2>/dev/null | grep -q '(checks'; then
      if grep -qE 'AssertionError|ERR_ASSERTION|not ok [0-9]|FAIL: |FAILED LANES|_GATE FAIL|Expected:|Tests? +[0-9]+ failed|error TS[0-9]+' "$S/evidence-$fixpr.md"; then
        nc=$(( $(cat "$S/nochange-real-$fixpr" 2>/dev/null || echo 0) + 1 )); echo "$nc" > "$S/nochange-real-$fixpr"
        { echo; echo "## AUTOPILOT NOTE (lesson 92, $(date -u +%FT%TZ)): the previous round changed NOTHING, but the evidence above shows real test/assertion failures on this head. They are caused by this PR until proven otherwise: find which file asserts what, fix the root cause (update the contract/test that encodes the old behaviour ONLY when the PR intentionally changed that behaviour, and say so in the PR body), and re-run that exact test locally."; } >> "$S/repair-notes-$fixpr.md"
        if [ "$nc" -ge 2 ]; then
          task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
          echo "$fixpr nochange-real $S/repair-notes-$fixpr.md" > "$S/ESCALATE-$fixpr"; mirror_esc "$fixpr"; rm -f "$S/nochange-real-$fixpr"
          log "PR #$fixpr: two no-change rounds on real test failures; escalated (lesson 92)"
          wake_sup "esc-$fixpr" "PR #$fixpr: two fix rounds made no change although CI shows real assertion failures (lesson 92). Evidence: baloot-state/repair-notes-$fixpr.md"
        else
          log "PR #$fixpr: no change, but CI shows real test failures; NOT re-running CI, back to fixing at high effort (lesson 92)"
          task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null
        fi
        exit 0
      fi
      log "PR #$fixpr: no change and no test/assertion classification; failed check remains unresolved, no CI rerun"
      task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0
    fi
    task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0
  fi
  prep_gate_and_fix; gate=$?
  sq=""
  if [ -e "$S/squash-$fixpr" ]; then
    git fetch -q origin main
    git merge-base --is-ancestor origin/main HEAD || premerge_main || true
    if git merge-base --is-ancestor origin/main HEAD; then
      sqhead=$(git rev-parse "origin/$br") || exit 0
      owner_grant verify-squash "$fixpr" "$sqhead" 1 >/dev/null || {
        fix_escalate AUTHORITY "Squash refused: exact current chained owner authorization required."
        exit 0
      }
      sqmsg=$(gh pr view "$fixpr" -R "$R" --json title -q .title 2>/dev/null); sqmsg=${sqmsg:-"squashed PR #$fixpr"}
      local_result=$(git commit-tree "HEAD^{tree}" -p origin/main -m "$sqmsg" -m "Squashed by the autopilot under a one-shot exact-head owner grant." -m "Co-Authored-By: Codex <noreply@openai.com>
Authored-by-agent: Codex") || { task_incident owner-squash-object-rejected "$sqhead"; exit 0; }
      git update-ref refs/pilot/pending-squash "$local_result" && git bundle create "$W/pending-squash.bundle" refs/pilot/pending-squash || exit 1
      _bundle_digest=$(squash_state stage "$CLAIM_GENERATION" < "$W/pending-squash.bundle") || exit 1
      owner_grant squash "$fixpr" "$sqhead" 1 "$local_result" "$br" "$_bundle_digest" > "$W/squash-authorized-head" || {
        fix_escalate AUTHORITY "Squash refused: need a fresh chained owner grant and exact retained result for $R #$fixpr head=$sqhead."
        exit 0
      }
      git reset -q --hard "$local_result" || exit 1
      sq=1; log "PR #$fixpr: exact squash result retained under pending owner authority"
      local_gate; gate=$?
    else
      log "PR #$fixpr: squash requested but origin/main is not merged yet; skipping this round"
    fi
  fi
  [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
  pe=$(gpush -q ${sq:+--force-with-lease="$br:$sqhead"} origin "HEAD:$br" 2>&1) || {
    log "push failed for #$fixpr: $(printf '%s' "$pe" | sed 's/\x1b\[[0-9;]*m//g' | tr '\n' ' ' | head -c 400)"
    # Lesson 50 (#1672: round 4 fixed the finding but the push died in a network outage; the lost round still counted and the PR
    # escalated): a round whose push failed for a NETWORK reason (after gpush's retries) is not counted toward escalation.
    printf '%s' "$pe" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' \
      && { log "PR #$fixpr: push lost to a network error; central attempt remains charged pending custody recovery"; }
    # Supervisor 2026-11-01 (root fix, #1797 was escalated for a RACE, not for a defect): the PR branch moved between this slot's fetch and its push (the merge slot
    # or another slot pushed to it, for example "merged with main in the slot"): "rejected ... (fetch first)". That is not a failed fix round. Merge the new remote
    # commits (never force, never rewrite history), push again once, and do not count the round. Not for the squash path (that one is a deliberate force-with-lease).
    if [ -z "$sq" ] && printf '%s' "$pe" | grep -qE 'fetch first|non-fast-forward'; then
      log "push for #$fixpr rejected because the branch moved; merging origin/$br and retrying once"
      if git fetch -q origin "$br" && git merge -q --no-edit "origin/$br" > /dev/null 2>&1; then
        # deep review 2026-11-08: the merged tree was never gated; gate it before publishing (and record the foreign push)
        log "WARN: claimed PR #$fixpr received a push from another writer; gating the merged tree before retrying"
        prep_gate_and_fix; gate=$?
        [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
        if pe2=$(gpush -q origin "HEAD:$br" 2>&1); then
          [ -n "${LA_NEW:-}" ] && la_publish "$fixpr" "$LA_RB" "fix round $((cnt + 1)) of PR #$fixpr (appended entries archived before this round's first commit)"  # lesson 209
          : # Transport failure cannot roll back an already executed writer.
          [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
          log "PR #$fixpr fixed (push retried after the branch moved); pre-reviewing"; mark_prepared "$fixpr"; exit 0
        fi
        pe="$pe2"
      else
        git merge --abort 2>/dev/null
      fi
    fi
    # Supervisor 2026-10-31 (root fix, #1794 failed the same pre-push typecheck 4 times in a row): only 400 characters of the hook output went to the log and
    # nothing reached the next fix round, so Codex never saw the type errors. The hook output IS the failure to fix: hand it over as the evidence file.
    if printf '%s' "$pe" | grep -q 'lefthook'; then
      { echo "# Pushing the last fix of this PR failed the repository pre-push hook, $(date -u +%FT%TZ)"
        echo "Run the same check locally, fix the errors below at the root (types, imports, the code that changed), and push again. Never use --no-verify, never skip or weaken the hook or any check."; echo
        printf '%s\n' "$pe" | sed 's/\x1b\[[0-9;]*m//g' | tail -80; } > "$S/repair-notes-$fixpr.md"
    fi
    task_pr_publish "$fixpr" gh pr edit "$fixpr" -R "$R" --remove-label autopilot:preparing > /dev/null; exit 0; }
  [ -n "${LA_NEW:-}" ] && la_publish "$fixpr" "$LA_RB" "fix round $((cnt + 1)) of PR #$fixpr (appended entries archived before this round's first commit)"  # lesson 209
  if [ -n "$sq" ]; then
    observed=$(git ls-remote origin "refs/heads/$br") || exit 1
    [ "${observed%%[[:space:]]*}" = "$local_result" ] || exit 1
    squash_state complete "$local_result" "$CLAIM_GENERATION" >/dev/null || exit 1
  fi
  [ "$gate" = 0 ] || { gate_failed "$fixpr"; exit 0; }
  log "PR #$fixpr fixed; pre-reviewing"; mark_prepared "$fixpr"; exit 0
fi

