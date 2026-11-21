tg() {
  local f=/home/khalid/.config/baloot-autopilot/telegram.env
  [ "${BALOOT_NOTIFY:-0}" = 1 ] && [ -r "$f" ] || return 0
  ( . "$f"; [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ] && \
    curl -sS -o /dev/null "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" --data-urlencode "text=Baloot: $1" )
}
c21_review() { # pr, immutable reviewed head; failure is infrastructure, never an optional review.
  local pr=$1 head=$2 lfile rc
  lfile=$(mktemp "$W/c21b-$pr-$head.XXXXXX.md") || return 2
  timeout 1800 nice -n 15 python3 "$D/sup/isolate.py" --flow luna-review --workspace "$W" --docs -- codex exec --skip-git-repo-check -m gpt-6-luna -c model_reasoning_effort=high -s read-only -C "$W/repo" -o "$lfile" \
    "Adversarial pre-push review of git diff origin/main...HEAD in this worktree (Khalid9814/baloot-platform). Read AGENTS.md. Find only concrete P0/P1/P2 defects with a reproduction for each. Do not modify files. Output: one line per finding 'Pn | path:line | defect | reproduction', or exactly 'NO FINDINGS'." > "$lfile.log" 2>&1
  rc=$?
  if [ "$rc" != 0 ] || [ ! -s "$lfile" ] || ! python3 "$D/sup/launch_accounting.py" --session-ran "$lfile.log" 0 "$rc" || \
      [ "$(git rev-parse HEAD)" != "$head" ] || ! python3 - "$lfile" <<'PYREVIEW'
from pathlib import Path
import re, sys
text = Path(sys.argv[1]).read_text().strip()
# Every line belongs to the closed result grammar. Prose qualifications and
# mixed success/finding results cannot attest a completed review.
finding = r'P[0-2] \| [^\s|]+:[1-9][0-9]* \| [^|\n]*\S[^|\n]* \| [^|\n]*\S[^|\n]*'
sys.exit(0 if text == 'NO FINDINGS' or (text and all(re.fullmatch(finding, line) for line in text.splitlines())) else 1)
PYREVIEW
  then
    log "PR #$pr C21b infrastructure failure; no handoff; see $lfile.log"
    return 2
  fi
  printf '%s\n' "$head" > "$lfile.head" || return 2
  { echo; echo "BRIEF-CORE C21b INDEPENDENT LUNA PRE-REVIEW, completed by the pilot on head $head (file $lfile)."
    echo 'Treat every P0/P1 line as a finding unless you demonstrate it is wrong:'; cat "$lfile"; } >> "$W/review.md" || return 2
  RB_LUNA=$lfile
  log "PR #$pr C21b Luna pre-review recorded for $head"
}
prereview() { # pr -> 0 approved, 1 blocked (evidence written), 2 review could not run
  local pr=$1 v pid base review_head _review_pr=$1
  git fetch -q origin main
  # Main may have moved while the PR was being fixed; the review's Git checks need it merged in first.
  if ! git merge-base --is-ancestor origin/main HEAD; then
    if premerge_main; then
      setup_tree || return 2
      gpush -q origin "HEAD:$(git rev-parse --abbrev-ref HEAD)" || { log "PR #$pr: push of the main merge failed; not reviewing an unpublished head"; return 2; }
    else log "PR #$pr: main moved with real conflicts; the merge slot sends it back"; return 2; fi
  fi
  # Lesson 204: the cloud auto-review and the Codex bot start on this same published head now, in parallel with this pre-review.
  author_selfcheck "$pr" --stage-only || return 1
  # A successful same-round repair must be published before any reviewer sees this head.
  local checked_branch
  checked_branch=$(git branch --show-current)
  if [ "$(git rev-parse HEAD)" != "$(git rev-parse "origin/$checked_branch")" ]; then
    _author_selfcheck_passed=1 _review_defer_body=1 gpush -q origin "HEAD:$checked_branch" || return 2
  fi
  if [ -e .autopilot/pr-body-update.md ]; then
    published_head_matches "$pr" || return 2
    if ! cmp -s .autopilot/pr-body-current.md .autopilot/pr-body-update.md; then
      claim_fence "$pr" && lease_publish gh pr edit "$pr" -R "$R" --body-file .autopilot/pr-body-update.md > /dev/null || return 2
    fi
    published_head_matches "$pr" || return 2
    GH_NOCACHE=1 gh pr view "$pr" -R "$R" --json body --jq .body > .autopilot/pr-body-current.md.tmp || return 2
    mv .autopilot/pr-body-current.md.tmp .autopilot/pr-body-current.md || return 2
    rm -f .autopilot/pr-body-update.md .autopilot/pr-body-update-head || return 2
  fi
  publication_gate && published_head_matches "$pr" || return 2
  review_head=$(git rev-parse HEAD)
  base=$(git merge-base origin/main HEAD)
  git diff "$base" HEAD > "$W/diff.patch" && [ -s "$W/diff.patch" ] || { log "PR #$pr: empty or failed review diff"; return 2; }
  pid=$(pilot_patch_id "$base" HEAD) || { log "PR #$pr: invalid review patch-id"; return 2; }
  RB_HEAD=""; RB_LUNA=""; rb_start "$pr" "$(git rev-parse HEAD)"
  printf '%s\n' \
    "Independent review of pull request #$pr in Khalid9814/baloot-platform. The diff against main is in $W/diff.patch." \
    "EVIDENCE HEADS (supervisor 2026-11-07, #1558 looped on it): a PR body may cite an earlier evidence commit (local checks, a database-lane log) when later heads differ from it only by merges of main; that is not a finding as long as the body labels it as an earlier commit. Never block because the body does not restate the newest head sha; GitHub CI on the newest head is the authority." \
    "Run the AGENTS.md Git checks first. Check the diff against AGENTS.md, /home/khalid/work/codex-tasks/SUPERVISOR_RULES.md and the roadmap item or" \
    "problems, missing required evidence or tests, scope creep, and symptom patches that leave the root cause in place (owner rule 2026-10-29). For EVERY deleted or rewritten test case (it/test/describe blocks, python test_ functions), name the production code it covered and confirm that code was removed too; if any covered behaviour still exists (even one half of a combined test) the deletion is test weakening and must BLOCK (supervisor 2026-10-29, #1743). EXCEPTION (supervisor 2026-10-30, #1764): a test that only asserts SOURCE TEXT of a file (readFileSync plus toContain/toMatch on code) is not a behaviour test; if the PR replaces it with behavioural tests that run the same behaviour through its real entry point (rendered screen, exported function, route inject) and the evidence lists the old title and the replacement titles in a 'Removed or changed tests' table, that is an upgrade and must NOT block. Do not modify any file." \
    "SUPERVISOR RULING 2026-10-29T15:30Z (file overlap, reviewer): the no-file-overlap rule governs A1 STARTS only. Never block a GAP-P0-MACHINES-S1 batch or other non-A1 PR for overlapping another open PR on contracts/state_machine_test_bindings.json, the GAP-P0-MACHINES-S1 count sentence in drafts/plan-100/PLAN-REMAINING-2026-10-28.json/.md, or ci.yml DB-job env lines; the only requirement is that the row 7 sentence matches THIS PR bindings summary after merging main (the second PR to merge reconciles it)." \
    "EXHAUSTIVE FINDINGS RULE (supervisor 2026-10-31, owner-approved): list EVERY real defect you can find in ONE pass, as a complete numbered list, and end the list with the line ALL-FINDINGS-LISTED. Do not hold findings back for later rounds. After a round that fixed all listed items, a later review may only block for (a) a listed item still open, (b) a defect introduced by the fix delta, or (c) a defect in unchanged code that is a real security, money or data-loss problem, which must be marked NEW with the reason it was missed. Style, naming, extra hardening and optional evidence polish are never blocking. CONVERGENCE RULE (owner-approved 2026-11-03 «اعتمد»): on the SECOND and later review of a PR, verify ONLY that every previously listed finding is fixed and that the fix delta broke nothing. Any NEW finding of severity P2 or lower on code the fix delta did not change is NON-BLOCKING: list it under a final section FOLLOW-UPS (one line each: file:line, problem, suggested task) and still APPROVE. Only a NEW P1/P0 (security, money, data loss that is reachable today) may block, marked NEW with the reason it was missed. A SUPERVISOR RULING recorded in the PR evidence or guidance is binding: do not re-raise a finding the supervisor ruled non-blocking or deferred. EVIDENCE CURRENCY (supervisor 2026-10-31, #1782 lost rounds to this): raw gate transcripts only need to be current as of the writer's last NON-MERGE commit; a later merge of main does not require re-recorded transcripts when your own independent run of the same command on the reviewed head passes (cite your exit code). Do not block for evidence that predates a main merge in that case. INDEPENDENT VERIFICATION COUNTS (supervisor 2026-11-01, root fix for evidence loops): raw transcripts exist to PROVE a gate passed. When you ran the same command yourself on the reviewed head and it exited 0, a missing or summarized transcript for that command in the writer evidence is NOT a blocking finding: cite your own exit code and move on. Block for evidence only when you could not run the command (say why) or when the written claim contradicts what you observed." \
    "If the environment (not the code) prevents the review, the FIRST line must be \"VERDICT: ENV_ERROR\"." \
    "Otherwise the FIRST line must be exactly \"VERDICT: APPROVE\" or \"VERDICT: BLOCK\", then reasons with file:line." > "$W/review.md"
  # Owner 2026-10-30 (consultation item 9): carry review state forward instead of re-reviewing from zero each round
  # (249 pre-review blocks). The previous BLOCK (with its reviewed SHA) and any supervisor guidance go into the packet.
  if [ -s "$S/last-block-$pr.md" ]; then
    prev=$(head -1 "$S/last-block-$pr.md")
    { echo; echo "PREVIOUS REVIEW STATE (your earlier BLOCK on $prev; the PR was fixed since):"
      tail -n +2 "$S/last-block-$pr.md" | head -c 8000
      echo; echo "Delta since that review (main merges excluded): run \`git diff $prev HEAD -- . ':!README.md' ':!contracts/package_file_manifest.json' ':!docs/code-map'\`."
      echo "Start your answer (after the VERDICT line) with a table: each previous finding -> FIXED (cite the fixing file:line) or STILL OPEN. Any STILL OPEN finding keeps the verdict BLOCK."
      echo "Then review the delta, widening scope only where the fixes change surrounding behaviour. Mark any finding about code unchanged since $prev as NEW and explain why it was not raised before; raise it only if it is a real defect."
    } >> "$W/review.md"
  fi
  # The fix run moves guidance-<pr>.md to guidance-used-<pr>-<ts>.md before review, so take the newest of either.
  standing_guidance "$pr" "$W/standing-guidance.md" && { echo; echo "SUPERVISOR GUIDANCE given to the writer for this PR, all rounds (verify it was followed exactly; a later entry overrides an earlier one):"; cat "$W/standing-guidance.md"; } >> "$W/review.md"
  # Lesson 73 (#1686: 32 rounds; pre-review blocked on "GitHub CI job skipped" for a DRAFT): CI of a draft cannot exist yet.
  { echo; echo "PRE-REVIEW SCOPE (pilot rule, lesson 73): this PR is a DRAFT; GitHub heavy jobs skip on drafts, so missing or skipped"
    echo "GitHub CI results are expected here and are NOT a finding. The merge slot marks the PR ready at its turn and the merge gate"
    echo "requires every required check green on the exact head before merge. Judge only what you can verify locally: code, focused tests,"
    echo "scope, body evidence of the commands that were run."
    [ -e "$S/github-ci-only-$pr" ] && echo "This PR runs under the owner CI-cost exception (github-ci-only): heavy LOCAL commands are not required either."
  } >> "$W/review.md"
  rm -f "$W/review.out"
  # Owner 2026-10-30: sensitive PRs are reviewed by gpt-6.1-sol, routine ones by gpt-6.1-terra (route-model.sh decides from the
  # changed files). A terra run that yields no verdict is repeated once with sol, so a model problem never blocks a PR.
  # Lesson 199: the pilot completes required C21b outside the writer sandbox before handoff.
  if git -C "$W/repo" diff --name-only origin/main...HEAD 2>/dev/null | grep -qiE '(^|/)(verify-[^/]*|[^/]*verifier[^/]*|[^/]*validator[^/]*|move-identity/[^/]*|[^/]*fixture-isolation[^/]*|[^/]*guard[^/]*|[^/]*gate[^/]*|[^/]*evidence[^/]*|[^/]*queue[^/]*|[^/]*lock[^/]*|[^/]*admission[^/]*)\.(m?js|ts|sh|py|dart)$|^(AGENTS\.md|CLAUDE\.md|\.codex/|docs/agents/)'; then
    c21_review "$pr" "$review_head" || return 2
    if grep -qE '^P[01] ' "$RB_LUNA"; then
      { echo "# Why PR #$pr left the queue (review, $(date -u +%FT%TZ))"; cat "$RB_LUNA"; } > "$S/repair-notes-$pr.md"
      rb_block "$pr" "$RB_LUNA"; return 1
    fi
  fi
  if [ -e /home/khalid/work/baloot-autopilot3/baloot-state/internal-review-off ]; then printf 'VERDICT: APPROVE\nInternal terra review disabled by owner 2026-11-03 («ب»): the GitHub Codex bot reviews every ready PR (merge_gate requires it on the exact sha) and the supervisor reviews; no Codex review run here.\n' > "$W/review.out"; log "PR #$pr pre-review skipped (internal review off; owner 2026-11-03)"; else
  rmodel=$(bash "$D/route-model.sh" "$W/repo" 2> "$W/route.why"); rmodel=${rmodel:-$REVIEW_MODEL}
  # Polish fix 3 (lesson 186): verifier/guard PRs cycled on bypasses found one per round (#1692/#1697/#1705/#1706): the pre-review
  # must ATTACK them up front, listing every bypass it can construct, not only judge the diff.
  if git -C "$W/repo" diff --name-only origin/main...HEAD 2>/dev/null | grep -qE '(^|/)(verify-[^/]*|[^/]*verifier[^/]*|move-identity/[^/]*|[^/]*fixture-isolation[^/]*|[^/]*guard[^/]*)\.(m?js|ts|sh|py)$'; then
    printf '\n\n%s\n' "ADVERSARIAL REVIEW REQUIRED (verifier/guard change): before your verdict, actively try to make the changed verifier or guard ACCEPT something it must reject (write and run small probes: syntax look-alikes, defaults, aliases, wrong commands/arguments, masked exit codes, missing files). List EVERY bypass you construct in one review, each with its probe and result; do not stop at the first." >> "$W/review.md"
  fi

  log "PR #$pr pre-review model=$rmodel ($(head -c 110 "$W/route.why" | tr '\n' ' '))"
  EFFORT=high ISOLATION_FLOW=prep-review CODEX_MODEL=$rmodel codex_run "$W/repo" "$W/review.md" "$W/review.out"
  if [ "$rmodel" != "$REVIEW_MODEL" ] && ! head -1 "$W/review.out" 2>/dev/null | tr -d '\r' | grep -qE '^VERDICT: (APPROVE|BLOCK)$'; then
    log "PR #$pr $rmodel gave no verdict; repeating pre-review with $REVIEW_MODEL"; rm -f "$W/review.out"
    EFFORT=high ISOLATION_FLOW=prep-review CODEX_MODEL=$REVIEW_MODEL codex_run "$W/repo" "$W/review.md" "$W/review.out"
  fi
  fi  # internal-review-off
  git reset -q --hard HEAD; git clean -qfd -e .autopilot
  v=$(head -1 "$W/review.out" 2>/dev/null | tr -d '\r')
  if [ "$v" = "VERDICT: APPROVE" ] && [ "$(git rev-parse HEAD)" = "$review_head" ] && [[ "$pid" =~ ^([0-9a-f]{40}|[0-9a-f]{64})$ ]] && published_head_matches "$pr"; then
    echo "$review_head $pid" > "$S/approved-$pr"; cp "$W/review.out" "$S/approved-review-$pr.md"
    rm -f "$S/last-block-$pr.md"
    # Evidence rule (supervisor 2026-10-25): publish every verdict, APPROVE included, so merge receipts cite a posted original.
    rsha=$(git -C "$W/repo" rev-parse HEAD 2>/dev/null)
    lease_publish gh pr comment "$pr" -R "$R" --body "Codex autopilot pre-review (APPROVE) on head \`${rsha}\`, net-diff patch-id \`${pid}\`:

$(head -c 6000 "$W/review.out")" > /dev/null || return 2
    python3 "$D/sup/merge_author.py" --author-only --state "$S" --pr "$pr" --head "$rsha" || return 2
    log "PR #$pr pre-review APPROVE posted and retained on ${rsha:0:8}"
    log "PR #$pr pre-review approved"; return 0
  fi
  if [ "$v" = "VERDICT: BLOCK" ]; then
    { echo "# Why PR #$pr left the queue (review, $(date -u +%FT%TZ))"; cat "$W/review.out"; } > "$S/repair-notes-$pr.md"
    { git -C "$W/repo" rev-parse HEAD; cat "$W/review.out"; } > "$S/last-block-$pr.md"
    rb_block "$pr" "$W/review.out"  # lesson 204: no fix round until the cloud auto-review and the bot reported on this head (max 40 min)
    lease_publish gh pr comment "$pr" -R "$R" --body "Codex autopilot pre-review:

$(head -c 6000 "$W/review.out")" > /dev/null
    log "PR #$pr pre-review blocked"
    # Lesson 74 (owner 2026-11-09 «المفترض ما تتكرر»): the SAME blocking finding three reviews in a row means more rounds will not
    # help (#1686: 32 rounds on evidence the process made impossible). Stop the loop and hand it to the supervisor with that reason.
    local sig prev n=1; sig=$(python3 -B /home/khalid/work/baloot-autopilot3/sup/block-sig.py "$W/review.out" 2>/dev/null)
    if [ -n "$sig" ]; then
      read -r prev n < "$S/block-sig-$pr" 2>/dev/null || { prev=""; n=0; }
      if [ "$sig" = "$prev" ]; then n=$((n + 1)); else n=1; fi
      echo "$sig $n" > "$S/block-sig-$pr"
      if [ "$n" -ge 3 ]; then
        gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null
        echo "$pr repeat-finding $S/evidence-$pr.md" > "$S/ESCALATE-$pr"; mirror_esc "$pr"; rm -f "$S/block-sig-$pr"
        log "PR #$pr: the same review finding blocked $n reviews in a row; escalated (check whether the process makes the fix impossible)"
        wake_sup "rep-$pr" "PR #$pr: SAME review finding blocked $n reviews in a row (lesson 74). Check the process, not the code: is the required fix or evidence impossible at this stage? Evidence: baloot-state/evidence-$pr.md; handle ESCALATE-$pr."
      fi
    fi
    return 1
  fi
  log "PR #$pr pre-review could not run; merge slot will review"; return 2
}
mark_prepared() { # pr: pre-review, then prepared (draft) or back to needs-fix
  local pr=$1 rc
  # prereview completes self-check repairs, publishes and verifies their HEAD
  # before collecting review metadata. Do not reject a local repair before that.
  claim_fence "$pr" || return 1
  prereview "$pr"; rc=$?
  if [ "$rc" = 1 ]; then
    # A review BLOCK on the published head remains a needs-fix handoff. Local
    # writer work that never reached that head must retain initial custody.
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null && published_head_matches "$pr"
  elif [ "$rc" = 0 ] && published_head_matches "$pr"; then
    lease_publish gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:needs-fix --add-label autopilot:prepared > /dev/null || return 1
    # Owner 2026-11-04 07:05Z («نعم طبقه»): request the Codex bot review as soon as a PR is prepared, so its findings are
    # fixed while the PR waits in the queue instead of costing a merge-slot round (28 of 45 send-backs on 2026-11-03/04).
    local hs; hs=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
    if [ -n "$hs" ] && [ ! -e "$S/botreq-$hs" ]; then
      lease_publish gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$hs" && log "PR #$pr prepared: early Codex bot review requested on ${hs:0:8}"
    fi
  else
    log "PR #$pr: publication/review could not be established; no prepared handoff"
    return 1
  fi
}
