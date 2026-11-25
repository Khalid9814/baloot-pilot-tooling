if [ -s "$S/current" ]; then
  read -r pr W < "$S/current"
  . "${BALOOT_SOURCE_ROOT:-$D}/sup/resource-lifetime.sh"
  [ ! -d "$W" ] || resource_lease "$W" || exit 0
  [ ! -d "$S/slot-disposition-$pr" ] || { log "PR #$pr waits for its pending disposition"; exit 0; }
  source "${BALOOT_SOURCE_ROOT:-$D}/sup/merge-slot-yield.sh"; merge_slot_yield || exit 0
  # Supervisor 2026-10-25: a hold label set while the PR is in the slot must free the slot (never merge a held PR).
  _held=$(gh pr view "$pr" -R "$R" --json labels --jq '[.labels[].name] | (index("autopilot:hold") != null) or (index("autopilot:needs-fix") != null) or (index("autopilot:escalated") != null)' 2>/dev/null) || exit 0  # deep review: unreadable = wait
  if [ "$_held" != false ]; then
    rm -f "$S/current" "$S/fix" "$S/reviewed"; log "PR #$pr has autopilot:hold or needs-fix (supervisor); merge slot freed"; exit 0
  fi
  # Supervisor 2026-11-02 (root fix): an environment escalation older than 15 min is retried automatically instead of freezing the merge lane.
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE" && [ -n "$(find "$S/ESCALATE" -mmin +15 2>/dev/null)" ]; then log "PR #$pr environment escalation older than 15 min: clearing it and retrying"; rm -f "$S/ESCALATE"; fi
  if [ -e "$S/ESCALATE" ] && grep -q ' env ' "$S/ESCALATE"; then log "PR #$pr waiting for supervisor (environment)"; exit 0; fi
  info=$(gh pr view "$pr" -R "$R" --json state,headRefOid,mergeable) || { log "gh view failed"; exit 0; }
  state=$(echo "$info" | jq -r .state)
  if [ "$state" = MERGED ]; then
    _task_close_hold="$S/ESCALATE-task-close-$pr"
    _task_close_missing="$S/task-close-missing-repo-$pr"
    _task_close_refusal="$S/task-close-refusal-$pr"
    _task_close_missing_alert="$S/task-close-alert-missing-repo-$pr"
    _task_close_refusal_alert="$S/task-close-alert-refusal-$pr"
    _task_close_clear() {
      rm -f "$_task_close_hold" "$_task_close_missing_alert" "$_task_close_refusal_alert"
    }
    if [ ! -d "$W/repo" ]; then
      printf 'PR %s merged; Task close waits for checkout %s\n' "$pr" "$W/repo" > "$_task_close_hold"
      touch "$_task_close_missing"
      if [ ! -e "$_task_close_missing_alert" ]; then
        tg "⚠️ PR #$pr merged; Task close waits for checkout $W/repo"
        touch "$_task_close_missing_alert"
      fi
      log "PR #$pr merged Task close held: checkout unavailable at $W/repo"
      exit 0
    fi
    if [ -e "$_task_close_missing" ]; then
      rm -f "$_task_close_missing" "$_task_close_missing_alert"
    fi
    _task_close_output="$W/task-close-$pr.log"
    if ! /usr/bin/python3 -B \
      "$D/sup/task_close/cli.py" \
      --state "$S" \
      --repo "$W/repo" \
      --pr "$pr" >"$_task_close_output" 2>&1; then
      _task_close_reason=$(head -c 240 "$_task_close_output")
      printf 'PR %s merged; Task close refused: %s\n' "$pr" "$_task_close_reason" > "$_task_close_hold"
      touch "$_task_close_refusal"
      if [ ! -e "$_task_close_refusal_alert" ]; then
        tg "⚠️ PR #$pr merged; Task close needs supervisor: $_task_close_reason"
        touch "$_task_close_refusal_alert"
      fi
      log "PR #$pr merged Task close refused: $_task_close_reason"
      exit 0
    fi
    _task_close_clear
    rm -f "$_task_close_missing" "$_task_close_refusal" "$S/ESCALATE-task-close-$pr"
    merged=$((merged + 1)); echo "$merged" > "$S/merged"; rm -f "$S/current" "$S/fix" "$S/reviewed"
    log "PR #$pr merged ($merged/$GOAL)"; tg "✅ اندمج PR #$pr ($merged/$GOAL)"
    # Owner 2026-10-23: keep the Issue #1476 tracker current after every merge (async; log: tracker.log).
    systemd-run --user --collect --unit="baloot-tracker-$pr-$(date +%s)" /usr/bin/python3 -B "$D/sup/run-landed.py" tracker-merge.sh "$pr" > /dev/null 2>&1 || true
    [ "$merged" -ge "$GOAL" ] && { touch "$S/STOP"; tg "🏁 اكتملت التجربة: $GOAL PRs اندمجت"; }
    exit 0
  fi
  if [ "$state" = CLOSED ]; then rm -f "$S/current" "$S/fix" "$S/reviewed"; log "PR #$pr closed"; exit 0; fi
  mstate=$(gh pr view "$pr" -R "$R" --json mergeStateStatus,mergeable --jq 'if .mergeable == "CONFLICTING" then "DIRTY" else .mergeStateStatus end')
  hbr=$(gh pr view "$pr" -R "$R" --json headRefName --jq .headRefName)
  behind=$(gh api "repos/$R/compare/main...$hbr" --jq .behind_by 2>/dev/null) && [[ $behind =~ ^[0-9]+$ ]] || behind=1  # deep review: error bodies land on stdout
  [ "$mstate" != DIRTY ] && [ "${behind:-0}" -gt 0 ] && mstate=BEHIND
  if [ "$mstate" = DIRTY ]; then
    # Supervisor 2026-10-31 (root fix, #1788 sent back 6 s after taking the slot): GitHub computes `mergeable` asynchronously, so for a short time after a
    # push (e.g. a prep slot merged main into the branch one minute earlier) it still reports CONFLICTING. If the pushed head ALREADY contains origin/main there is no
    # real conflict: wait (at most 10 min per head) instead of sending the PR back for a conflict that does not exist.
    sd="$S/stale-dirty-$pr"
    if ( cd "$W/repo" 2>/dev/null && git fetch -q origin main "$hbr" 2>/dev/null && git merge-base --is-ancestor origin/main "origin/$hbr" ); then
      headnow=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid 2>/dev/null)
      [ "$(cat "$sd" 2>/dev/null | cut -d' ' -f1)" = "$headnow" ] || echo "$headnow $(date +%s)" > "$sd"
      first=$(cut -d' ' -f2 "$sd"); age=$(( $(date +%s) - ${first:-0} ))
      if [ "$age" -lt 600 ]; then log "PR #$pr: GitHub still reports a conflict but the head ${headnow:0:8} already contains main (${age}s); waiting for GitHub to recompute"; exit 0; fi
    fi
    echo "merge conflict with main" > "$W/conflict.txt"; send_back conflicts "$W/conflict.txt" "$(printf '%s\n' "$info" | jq -r .headRefOid)"; exit 0
  fi
  if [ "$mstate" = BEHIND ]; then
    gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main"; rm -f "$S/reviewed"; exit 0; }
    log "PR #$pr: update-branch failed while BEHIND; not marking ready on a stale head"; exit 0  # deep review 2026-11-08
  fi
  # Deployment recovery is part of this admitted merge turn, after the early
  # owner exact-diff question and fresh independent review. Existing Ready heads
  # receive one bounded transition; prior wrapper successes never qualify CI.
  _ready_recovery_rc=0
  python3 "$D/sup/ci_contract.py" recover-ready --state "$S" --pr "$pr" \
    --head "$(printf '%s\n' "$info" | jq -r .headRefOid)" --repo "$W/repo" > "$W/ready-recovery.log" 2>&1 || _ready_recovery_rc=$?
  if [ "$_ready_recovery_rc" = 11 ]; then
    log "PR #$pr Ready proof recovery: $(cat "$W/ready-recovery.log"); waiting for post-Ready CI"
    exit 0
  elif [ "$_ready_recovery_rc" != 0 ]; then
    log "PR #$pr Ready proof recovery waits: $(head -c 300 "$W/ready-recovery.log")"
    exit 0
  fi
  # Its turn: conflict-free and current with main. Only now does a draft become ready (CI runs on ready PRs only).
  if [ "$(gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft)" = true ]; then
    # CI-COST-1 (owner 2026-10-24): clear the exact-head Codex bot review WHILE DRAFT (drafts skip every CI job), so a
    # bot finding never wastes a full CI + security cycle. The merge gate still re-checks the bot on the final sha.
    dsha=$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid)
    case "$(bot_state "$pr" "$dsha")" in
      none)
        if [ ! -e "$S/botreq-$dsha" ]; then
          gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$dsha"
          log "PR #$pr draft: Codex bot review requested on ${dsha:0:8} before marking ready"
        elif [ -n "$(find "$S/botreq-$dsha" -mmin +15)" ]; then
          # Bot silent for 15 min on a draft (owner 2026-10-27, was 45): fall back to the old order (the gate requests it again after ready).
          # Supervisor 2026-11-02 (owner gate, #1856/#1859/#1867 went ready with unanswered threads): every review thread is answered
          # with evidence and resolved BEFORE the PR becomes ready; an unaddressed thread sends it back instead.
          { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
          python3 "$D/sup/ci_contract.py" request-ready --state "$S" --pr "$pr" --head "$dsha" --repo "$W/repo" && log "PR #$pr marked ready (bot silent on draft ${dsha:0:8}; threads answered+resolved first; gate re-checks)"
        else log "PR #$pr draft: waiting for the Codex bot on ${dsha:0:8}"; fi
        exit 0 ;;
      findings)
        # Fresh findings use original_commit_id; old threads are verified first.
        slot_findings_inventory "$pr" "$dsha" "$W/bot-findings.json" || { log "PR #$pr: findings unreadable; waiting"; exit 0; }
        fresh=$(jq length "$W/bot-findings.json")
        if [ "${fresh:-1}" = 0 ]; then
          cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr"
          handle_threads "$pr" || exit 0
          rm -f "$S/botreq-$dsha"
          gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$dsha"
          log "PR #$pr draft: only old review threads were holding the bot back; verified and resolved them, bot review requested again on ${dsha:0:8}"
          exit 0
        fi
        # Owner rule 2026-11-05 (P2 after 3+ rounds): P2-only bot findings are deferred to a follow-up and resolved (sup/p2defer.sh).
        if bash "$D/sup/p2defer.sh" "$pr" "$dsha" >> "$D/sup/p2defer.log" 2>&1; then
          { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
          python3 "$D/sup/ci_contract.py" request-ready --state "$S" --pr "$pr" --head "$dsha" --repo "$W/repo" && log "PR #$pr marked ready (P2-only bot findings on ${dsha:0:8} deferred to follow-up, owner rule)"; exit 0
        fi
        { echo "The Codex bot reported findings on draft head $dsha before CI ran (SUPERVISOR_RULES section 4 item 2). Fix them; the review threads hold the details."
          # Include the findings verbatim (lesson 125).
          echo; echo "## Findings on ${dsha:0:8} (verbatim)"
          slot_findings_evidence "$pr" "$dsha" "$W/bot-findings.json"
        } > "$W/bot-findings.txt"
        send_back review "$W/bot-findings.txt" "$dsha"; exit 0 ;;
    esac
    # Supervisor 2026-11-02 (owner gate): answer with evidence and resolve every review thread BEFORE marking ready.
    { cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && handle_threads "$pr"; } || exit 0
    python3 "$D/sup/ci_contract.py" request-ready --state "$S" --pr "$pr" --head "$dsha" --repo "$W/repo" && log "PR #$pr marked ready (its turn; bot clean on ${dsha:0:8}; threads answered+resolved first)"; exit 0
  fi
  if false; then
    gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main"; rm -f "$S/reviewed"; exit 0; }
  fi
  # Exact-head CodeQL dispatch is owner-disabled; the merge gate still judges it.
  esha=$(echo "$info" | jq -r .headRefOid)
  if [ -n "$esha" ] && [ "$esha" != null ] && [ -n "$hbr" ] && [ "$hbr" != main ] && [ ! -e "$S/codeqlreq-$esha" ] && \
     [ "$(codeql_state "$esha")" = none ]; then
    : # owner 2026-11-04: heavy scans nightly only, no per-PR dispatch (was: early CodeQL dispatch)
  fi
  # Request exact-head bot review in parallel with CI.
  if [ -n "$esha" ] && [ "$esha" != null ] && [ ! -e "$S/botreq-$esha" ] && [ "$(bot_state "$pr" "$esha")" = none ]; then
    gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$esha" && \
      log "PR #$pr early Codex bot review requested on ${esha:0:8} (parallel with CI)"
  fi
  # Require Python tests when this head declares the split-out job.
  REQ="$REQUIRED"
  if [ -n "$esha" ] && [ "$esha" != null ] && gh api "repos/$R/contents/.github/workflows/ci.yml?ref=$esha" --jq .content 2>/dev/null | base64 -d 2>/dev/null | grep -q '^    name: Python tests$'; then
    REQ=$(echo "$REQUIRED" | jq -c '. + ["Python tests"] | unique')
  fi
  _ci=$(slot_checks "$esha" "$REQ") || { log "PR #$pr: authoritative CI inventory unreadable; waiting"; exit 0; }
  read -r failed real_fail green <<< "$_ci"
  fixes=$(cat "$S/fix" 2>/dev/null || echo 0)
  if [ "$failed" != 0 ]; then
    sha=$(echo "$info" | jq -r .headRefOid)
    _bad=$(awk -F'\t' 'NF && $2=="completed" && $3!="success" && $3!="skipped" && $3!="neutral"' "$W/checks-current.tsv")
    merge_check_evidence "$sha" "$_bad" > "$W/ci-failure.log"
    awk -F'\t' '$2=="completed" && $3=="cancelled" {print "- CANCELLED job " $1 " " $4}' "$W/checks-current.tsv" >> "$W/ci-failure.log"
    # MERGE-SPEED cost guard: CI failed, so the early CodeQL run on this sha cannot be used; cancel it if still running.
    cq_now=$(codeql_state "$sha"); cq_id=${cq_now%% *}; cq_st=$(echo "$cq_now" | cut -d' ' -f2)
    if [ "$cq_now" != none ] && [ "$cq_st" != completed ]; then
      gh run cancel "$cq_id" -R "$R" > /dev/null 2>&1 && log "PR #$pr early CodeQL run $cq_id cancelled (CI failed on ${sha:0:8})"
      rm -f "$S/codeqlreq-$sha"
    fi
    # One controlled same-head rerun for cancellation/infra.
    if [ "$real_fail" != 0 ] && grep -qE 'cannot fetch source comment [0-9]+: [A-Za-z]*(Error|Timeout|Disconnected|Reset|Aborted|Closed|IncompleteRead)|HTTP Error (5[0-9]{2}|429)|API rate limit exceeded|secondary rate limit' "$W/ci-failure.log" && \
       ! grep -qE ' FAIL |AssertionError|error TS|Failed Tests' "$W/ci-failure.log"; then real_fail=0; echo "- CANCELLED job (infrastructure: GitHub API unavailable)" >> "$W/ci-failure.log"; fi
    # Assertion/type failures remain repairs; time-budget-only failures get one rerun.
    nfail=$(grep -cE ' FAIL ' "$W/ci-failure.log"); ntmo=$(grep -cE 'Error: Test timed out in [0-9]+ ?ms' "$W/ci-failure.log")
    if [ "$real_fail" != 0 ] && [ "${nfail:-0}" -ge 1 ] && [ "$nfail" = "$ntmo" ] && ! grep -qE 'AssertionError|error TS|Hook timed out' "$W/ci-failure.log"; then
      real_fail=0; echo "- CANCELLED job (only vitest time-budget failures: CI load, re-run once)" >> "$W/ci-failure.log"
    fi
    # Lesson 159: one controlled rerun for untouched-area failures, recorded for follow-up.
    if [ "$real_fail" != 0 ] && [ ! -e "$S/timeout-rerun-$sha" ]; then
      _ft=$(grep -oE '(scripts|apps/[a-z0-9_-]+|packages/[a-z0-9_-]+)/[A-Za-z0-9_./-]+\.(test|spec|ci\.spec|qual-spec|real-postgres\.spec)\.(mjs|cjs|js|ts|mts)' "$W/ci-failure.log" | sort -u)
      if [ -n "$_ft" ]; then
        _pf=$(gh pr view "$pr" -R "$R" --json files --jq '.files[].path' 2>/dev/null)
        _touch=0
        for _t in $_ft; do
          _area=$(echo "$_t" | sed -E 's#^(scripts)/.*#\1/#; s#^(apps/[^/]+|packages/[^/]+)/.*#\1/#')
          echo "$_pf" | grep -q "^$_area" && { _touch=1; break; }
        done
        if [ "$_touch" = 0 ] && [ -n "$_pf" ]; then
          real_fail=0; echo "- CANCELLED job (failing tests in areas this PR does not touch: $(echo $_ft | tr '\n' ' '); controlled re-run once, lesson 159)" >> "$W/ci-failure.log"
          echo "- $(date -u +%F) PR #$pr ${sha:0:8}: $(echo $_ft | tr '\n' ' ') failed in an untouched area -> controlled re-run (lesson 159); root cause not established" >> "$S/flaky-followups.md"
        fi
      fi
    fi
    if [ "$real_fail" = 0 ] && grep -q '^- CANCELLED job' "$W/ci-failure.log" && [ ! -e "$S/timeout-rerun-$sha" ]; then
      _reruns=$(awk -F'\t' '$2=="completed" && ($3=="cancelled" || $3=="failure") {print $4}' "$W/checks-current.tsv" |
        sed -n 's#.*/actions/runs/\([0-9]*\)/job/.*#\1#p' | sort -u)
      if [ -n "$_reruns" ] && python3 "$D/sup/merge_slot.py" rerun --state "$S" --pr "$pr" --head "$sha" --diagnosis-file "$W/ci-failure.log" --runs $_reruns >"$W/rerun.log" 2>&1; then
        rm -f "$S/ESCALATE-rerun-$pr"
        log "PR #$pr controlled rerun confirmed on ${sha:0:8}"
      else
        printf '%s controlled-rerun unconfirmed; see %s/rerun.log\n' "$pr" "$W" > "$S/ESCALATE-rerun-$pr"
        log "PR #$pr controlled rerun waits for reconciliation; no code round"
      fi
      exit 0
    fi
    # The re-run attempt can take a moment to replace the cancelled entry in the rollup; do not send back on that stale view.
    if [ "$real_fail" = 0 ] && [ -e "$S/timeout-rerun-$sha" ] && [ $(( $(date +%s) - $(stat -c %Y "$S/timeout-rerun-$sha") )) -lt 300 ]; then
      log "PR #$pr waiting for the timeout re-run on ${sha:0:8}"; exit 0
    fi
    # Wait briefly for newly failed jobs to publish their logs.
    if [ "$real_fail" != 0 ] && python3 "$D/sup/check_log_status.py" "$S" "$pr" "$sha" "$W/ci-log-status.json"; then
      log "PR #$pr failed-job logs not yet available on ${sha:0:8}; bounded same-head wait"; exit 0
    fi
    send_back checks "$W/ci-failure.log" "$sha"; exit 0
  fi
  # Re-send a missing Ready webhook once after twelve minutes on this head.
  if [ "$green" != true ]; then
    [ -e "$S/waitsince-$esha" ] || touch "$S/waitsince-$esha"
    if [ $(( $(date +%s) - $(stat -c %Y "$S/waitsince-$esha") )) -ge 720 ]; then
      python3 "$D/sup/ci_contract.py" rekick-ready --state "$S" --pr "$pr" --head "$esha" --repo "$W/repo" > "$W/ready-rekick.log" 2>&1
      log "PR #$pr Ready webhook reconciliation: $(head -c 300 "$W/ready-rekick.log")"
    fi
    log "PR #$pr waiting for checks"; exit 0
  fi
  [ "$(cat "$S/reviewed" 2>/dev/null)" = "$esha" ] || rm -f "$S/reviewed"
  if [ ! -e "$S/reviewed" ]; then
    cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr" && git diff origin/main...HEAD > "$W/diff.patch" && [ -s "$W/diff.patch" ] || { log "PR #$pr: empty or failed review diff"; exit 1; }
    pid=$(pilot_patch_id "$(git merge-base origin/main HEAD)" HEAD) || { log "PR #$pr: invalid review patch-id"; exit 1; }
    if [ -n "$pid" ] && [ -s "$S/approved-$pr" ] && [ "$(cat "$S/approved-$pr")" = "$(git rev-parse HEAD) $pid" ]; then
      git rev-parse HEAD > "$S/reviewed"; log "PR #$pr pre-review valid on this exact head"
      # Evidence rule (supervisor 2026-10-25): state on the PR which posted approval is reused for this head.
      gh pr comment "$pr" -R "$R" --body "Merge slot: reusing the posted Codex autopilot pre-review APPROVE for head \`$(git rev-parse HEAD)\`. Its exact head and stable patch-id match the recorded review; patch-id \`${pid}\` recorded for this exact head." > /dev/null
    fi
  fi
  if [ ! -e "$S/reviewed" ]; then
    _slot_review_head=$(git -C "$W/repo" rev-parse HEAD) || exit 1
    cat > "$W/review.md" <<EOF
Author (Codex) complete final-head self-assessment of pull request #$pr in Khalid9814/baloot-platform, head $_slot_review_head. The diff is in $W/diff.patch; the PR text is in .autopilot/pr-body.md. Assess the full task scope, correctness, negative paths, tests, safety, and current-base compatibility yourself, including any integration with main. Record your own actual verdict and evidence. This is the author's assessment; Claude supplies the independent review separately. Do not claim another agent's agreement.
Check it against AGENTS.md, /home/khalid/work/codex-tasks/SUPERVISOR_RULES.md and the roadmap item it claims. OWNER DECISION 2026-10-24 (OWNER-2026-10-24-ACTIVE-TEN, Issue #1440): the active limit is TEN A1/plan PRs actively being implemented or fixed (was six); prepared PRs waiting for their merge turn still do not count, and the pairwise compatibility matrix still applies to every open PR and claim. OWNER DECISION 2026-10-23 (supersedes how OWNER-PARALLEL counts the six-PR limit): the limit of six counts only A1 PRs that are ACTIVELY being worked (being implemented or fixed). PRs that are prepared and only waiting for their merge turn do not count. The pairwise compatibility matrix still applies to all open PRs and claims.
EVIDENCE HEADS (supervisor 2026-11-07, #1558 looped on it): a PR body may cite an earlier evidence commit (local checks, a database-lane log) when later heads differ from it only by merges of main; that is not a finding as long as the body labels it as an earlier commit. Never block because the body does not restate the newest head sha; GitHub CI on the newest head is the authority.
Block only for real defects:
behaviour change where the item says none, broken contracts, security problems, missing required evidence or tests, scope creep.
EXHAUSTIVE FINDINGS RULE (supervisor 2026-10-31, owner-approved): list EVERY real defect you can find in ONE pass, as a complete numbered list, and end the list with the line ALL-FINDINGS-LISTED. Do not hold findings back for later rounds. After a round that fixed all listed items, a later review may only block for (a) a listed item still open, (b) a defect introduced by the fix delta, or (c) a defect in unchanged code that is a real security, money or data-loss problem, which must be marked NEW with the reason it was missed. Style, naming, extra hardening and optional evidence polish are never blocking. CONVERGENCE RULE (owner-approved 2026-11-03 «اعتمد»): on the SECOND and later review of a PR, verify ONLY that every previously listed finding is fixed and that the fix delta broke nothing. Any NEW finding of severity P2 or lower on code the fix delta did not change is NON-BLOCKING: list it under a final section FOLLOW-UPS (one line each: file:line, problem, suggested task) and still APPROVE. Only a NEW P1/P0 (security, money, data loss that is reachable today) may block, marked NEW with the reason it was missed. A SUPERVISOR RULING recorded in the PR evidence or guidance is binding: do not re-raise a finding the supervisor ruled non-blocking or deferred. EVIDENCE CURRENCY (supervisor 2026-10-31, #1782 lost rounds to this): raw gate transcripts only need to be current as of the writer's last NON-MERGE commit; a later merge of main does not require re-recorded transcripts when your own independent run of the same command on the reviewed head passes (cite your exit code). Do not block for evidence that predates a main merge in that case. INDEPENDENT VERIFICATION COUNTS (supervisor 2026-11-01, root fix for evidence loops): raw transcripts exist to PROVE a gate passed. When you ran the same command yourself on the reviewed head and it exited 0, a missing or summarized transcript for that command in the writer evidence is NOT a blocking finding: cite your own exit code and move on. Block for evidence only when you could not run the command (say why) or when the written claim contradicts what you observed.
Do not modify any file. If the environment (not the code) prevents the review, the FIRST line must be "VERDICT: ENV_ERROR".
Otherwise the FIRST line of your answer must be exactly "VERDICT: APPROVE" or "VERDICT: BLOCK", then reasons with file:line.
EOF
    if [ -s "$S/last-block-$pr.md" ]; then
      { echo; echo "PREVIOUS REVIEW STATE (earlier BLOCK on $(head -1 "$S/last-block-$pr.md")): start your answer after the VERDICT line with a table: each previous finding -> FIXED or STILL OPEN. A pre-review APPROVE already covers unchanged code; do not reopen settled items."
        tail -n +2 "$S/last-block-$pr.md" | head -c 6000; } >> "$W/review.md"
    fi
    # The outer review flow grants network through the proxy and read-only repo access.
    rm -f "$W/review.out"
    # Owner 2026-10-30: route-model.sh picks gpt-6.1-sol for sensitive PRs and gpt-6.1-terra for routine ones; no verdict -> repeat with sol.
    rmodel=$(bash "$D/route-model.sh" "$W/repo" 2> "$W/route.why"); rmodel=${rmodel:-$MODEL}
    log "PR #$pr merge-slot review model=$rmodel ($(head -c 110 "$W/route.why" | tr '\n' ' '))"
    # Supervisor 2026-11-02 (root fix): "Selected model is at capacity" (transient) made BOTH reviews return no verdict at 08:16Z, the slot wrote
    # ESCALATE "env" and the whole merge lane sat idle for 40+ min waiting for the supervisor. A missing verdict is retried (alternating the routed
    # model and the default one, with growing pauses) before it is treated as an environment problem.
    if [ -e /home/khalid/work/baloot-autopilot3/baloot-state/internal-review-off ]; then printf 'VERDICT: APPROVE\nNO REVIEW RAN HERE (this placeholder only lets the slot continue; it is not review evidence). Internal terra review disabled by owner 2026-11-03 («ب»); the independent review evidence is the cloud reviewer Claude review PASS line on the exact head, required by merge_gate; the GitHub Codex bot reviews every ready PR (merge_gate requires it on the exact sha) and the supervisor reviews; no Codex review run here.\n' > "$W/review.out"; log "PR #$pr merge-slot review skipped (internal review off; owner 2026-11-03)"; else
    rattempt=0
    for rm_try in "$rmodel" "$MODEL" "$rmodel" "$MODEL"; do
      rattempt=$((rattempt+1))
      if [ "$rattempt" -gt 1 ]; then log "PR #$pr review attempt $rattempt with $rm_try (previous attempt gave no verdict: $(grep -a -m1 -i 'capacity\|rate limit\|overloaded' "$W/review.out.log" 2>/dev/null | head -c 90))"; sleep $((rattempt*40)); fi
      rm -f "$W/review.out"
      # Independent review cannot grant a substantive repair writer.
      if CODEX_MODEL=$rm_try codex_run "$W/repo" "$W/review.md" "$W/review.out" read-only prep-review; then
        head -1 "$W/review.out" 2>/dev/null | tr -d '\r' | grep -qE '^VERDICT: (APPROVE|BLOCK)$' && break
      fi
      rm -f "$W/review.out" # A failed attempt cannot leave reusable partial APPROVE.
    done
    [ -s "$W/review.out" ] || { log "PR #$pr independent review produced no successful verdict"; exit 1; }
    fi  # internal-review-off
    git reset -q --hard HEAD; git clean -qfd -e .autopilot
    verdict=$(head -1 "$W/review.out" | tr -d '\r')
    [ "$(git -C "$W/repo" rev-parse HEAD)" = "$_slot_review_head" ] && \
      [ "$(gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid)" = "$_slot_review_head" ] || { log "PR #$pr head changed during author assessment"; exit 1; }
    gh pr comment "$pr" -R "$R" --body "Codex autopilot author-assessment on head \`$_slot_review_head\`:

$(head -c 6000 "$W/review.out")" > /dev/null || exit 1
    if [ "$verdict" = "VERDICT: ENV_ERROR" ] || [ -z "$verdict" ]; then
      log "PR #$pr review could not run (environment): $(sed -n 2,4p "$W/review.out" | tr '\n' ' ' | head -c 200)"
      tg "⚠️ مراجعة PR #$pr ما اشتغلت بسبب البيئة؛ المشرف يراجع"; printf '%s env %s\n' "$pr" "$W" > "$S/ESCALATE"; exit 0
    fi
    if [ "$verdict" != "VERDICT: APPROVE" ]; then send_back review "$W/review.out" "$_slot_review_head"; exit 0; fi
    python3 "$D/sup/merge_author.py" --author-only --state "$S" --pr "$pr" --head "$_slot_review_head" || exit 1
    [ "$(git -C "$W/repo" rev-parse HEAD)" = "$_slot_review_head" ] || { log "PR #$pr head changed during review"; exit 1; }
    printf '%s\n' "$_slot_review_head" > "$S/reviewed"
  fi
  # The ruleset requires every review conversation resolved; verify each against the head first.
  cd "$W/repo" && git fetch -q origin && git reset -q --hard "origin/$hbr"
  handle_threads "$pr" || exit 0
  # Repository merge gate (SUPERVISOR_RULES section 4): Codex bot on this sha, manual CodeQL success on this sha, receipt.
  merge_gate "$pr" "$hbr" > "$W/merge-gate.last" 2>&1; _gate_rc=$?
  cat "$W/merge-gate.last"
  if [ "$_gate_rc" != 0 ]; then
    if [ "$(awk '{print $1}' "$S/current" 2>/dev/null)" = "$pr" ]; then
      slot_blocker "gate-$pr" merge-gate-refused "merge-gate rc=$_gate_rc log=$W/merge-gate.last" "${GATE_SHA:-}" "$pr" "$(tail -c 600 "$W/merge-gate.last")"
    else
      slot_clear_blocker "gate-$pr" || exit 1
    fi
    exit "$_gate_rc"
  fi
  slot_clear_blocker "gate-$pr" || exit 1
    if [ ! -e "$S/MERGE_APPROVED" ]; then
    [ -e "$S/ready-$pr" ] || { touch "$S/ready-$pr"; tg "🟢 PR #$pr جاهز للدمج (الفحوص الخمسة ناجحة والمراجعة موافقة) — ينتظر موافقتك على الدمج التلقائي"; }
    log "PR #$pr ready; waiting for owner merge approval"; exit 0
  fi
  # Owner requirement: archive every main-side deleted file before merging.
  dels=$(git diff --diff-filter=D --name-only origin/main...HEAD)
  if [ -n "$dels" ]; then
    bk=/home/khalid/work/baloot-backups/deleted-files/pr$pr-$(date -u +%Y%m%dT%H%M%SZ)
    if mkdir -p "$bk" && echo "$dels" > "$bk/deleted-files.txt" && \
       echo "pr=$pr head=$GATE_SHA main=$(git rev-parse origin/main)" > "$bk/meta.txt" && \
       echo "$dels" | tr '\n' '\0' | xargs -0 git archive --format=tar.gz -o "$bk/files.tar.gz" "$(git merge-base origin/main HEAD)" -- && \
       [ "$(tar -tzf "$bk/files.tar.gz" | grep -vc '/$')" -eq "$(echo "$dels" | wc -l)" ]; then
      log "PR #$pr deletes $(echo "$dels" | wc -l) files; backup saved in $bk"
    else
      log "PR #$pr deleted-files backup FAILED ($bk); merge held"; exit 0
    fi
  fi
  # Final guard refreshes the candidate/owner holders before the SHA-bound PUT.
  [ "$(cat "$S/reviewed" 2>/dev/null)" = "$GATE_SHA" ] || { rm -f "$S/reviewed"; log "PR #$pr needs review on final head $GATE_SHA"; exit 0; }
  _judged_base=$(git -C "$W/repo" rev-parse origin/main) || { log "PR #$pr judged base unreadable"; exit 0; }
  _guard_rc=0
  python3 "$D/sup/merge_slot.py" guard --state "$S" --pr "$pr" --head "$GATE_SHA" --base "$_judged_base" --repo "$W/repo" || _guard_rc=$?
  case "$_guard_rc" in 12|13) merge_slot_yield; exit 0 ;; 0) : ;; *) exit 0 ;; esac
  if (
    flock -x 7 || exit 1
    # Check and PUT share the lifecycle mutex. A stop cannot enter between them.
    python3 - "$D/sup" "$S" "$pr" <<'LIFECYCLE' || exit 1
import sys
sys.path.insert(0,sys.argv[1])
from pr_lifecycle import apply_locked
apply_locked(sys.argv[2],int(sys.argv[3]),'check')
LIFECYCLE
    slot_merge_intent "$pr" "$GATE_SHA" || exit 1
    gh api -X PUT "repos/$R/pulls/$pr/merge" -f merge_method=squash -f sha="$GATE_SHA"
  ) 7>"$S/.claimlock.mutex" > "$W/merge-response.json" 2>"$W/merge.err"; then
    _merged_sha=$(jq -er 'select(.merged == true) | .sha | select(test("^[0-9a-f]{40}$"))' "$W/merge-response.json") || { slot_merge_reconcile "$pr"; log "merge response incomplete; durable intent retained until reconciled"; exit 0; }
    slot_merge_record "$_merged_sha" "$pr" "$GATE_SHA" || log "PR #$pr journal pending: durable intent will be reconciled"
    log "PR #$pr merge requested"
  else
    log "PR #$pr merge failed: $(head -c 300 "$W/merge.err")"
    # An out-of-date head needs base integration. On an ambiguous PUT response,
    # trust GitHub's merged flag; never close/delete by a commit-subject heuristic.
    if [ "$(gh api "repos/$R/pulls/$pr" --jq .merged 2>/dev/null)" = true ]; then
      slot_merge_reconcile "$pr"
      log "PR #$pr is merged according to GitHub although the merge call errored; retain current for normal completion accounting next tick"; exit 0
    fi
    _mf="$S/mergefail-$GATE_SHA"; echo x >> "$_mf"
    if [ "$(wc -l < "$_mf")" -ge 3 ] && ! grep -qi "out of date" "$W/merge.err"; then
      { echo "Merge call failed 3 times on ${GATE_SHA:0:8}:"; cat "$W/merge.err"; } > "$W/merge-failure.log"
      printf '%s merge %s\n' "$pr" "$W" > "$S/ESCALATE-mergefail-$pr"
      log "PR #$pr merge failed 3 times on ${GATE_SHA:0:8}; escalated to the supervisor"
      send_back merge "$W/merge-failure.log" "$GATE_SHA"; exit 0
    fi
    if grep -qi "out of date" "$W/merge.err"; then
      gh pr update-branch "$pr" -R "$R" > /dev/null 2>&1 && { log "PR #$pr updated with main (merge said out of date)"; rm -f "$S/reviewed"; }
    fi
  fi
  exit 0
fi
