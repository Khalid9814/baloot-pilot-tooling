# Sourced by baloot.sh. Repository merge gate, /home/khalid/work/codex-tasks/SUPERVISOR_RULES.md section 4 (all conditions on the SAME head sha):
#  1. REVIEWER RECEIPT <sha>: PASS              -> posted here after every other condition holds
#  2. Codex bot finished on <sha> with no findings (codex-review-state marker), every bot thread answered + resolved
#  3. required CI green on <sha>                -> checked by baloot.sh before this
#  4. latest NIGHTLY Security Scans run on main succeeded (owner 2026-11-04: heavy scans nightly only; replaces MERGE-CODEQL)
#  5. no conflict with main                     -> checked by baloot.sh before this
#  6. squash merge with expectedHeadSha         -> baloot.sh merges with --match-head-commit "$GATE_SHA"
# Returns 0 = all met (GATE_SHA set), 1 = waiting (re-checked next tick), 2 = PR sent back (caller exits).

bot_state() { # pr sha -> clean | findings | none
  gh api "repos/$R/issues/$1/comments?per_page=100" --paginate \
    --jq '.[] | select(.user.login == "chatgpt-codex-connector[bot]") | .body' 2>/dev/null |
    python3 -c '
import json, re, sys
sha = sys.argv[1]; state = "none"; data = sys.stdin.read()
for m in re.finditer(r"codex-review-state:v1 (\{.*?\})\s*-->", data):
    try: cr = json.loads(m.group(1)).get("code_review", {})
    except Exception: continue
    if cr.get("commit_sha") == sha:
        # Supervisor 2026-10-25 (#1586): only a COMPLETED review with an explicit false is clean;
        # a running/pending summary (has_any_findings null) means the bot has not finished.
        # Supervisor 2026-10-28 (#1695): the bot edits ONE state comment in place and has_any_findings is sticky
        # across heads; judge by has_unresolved_findings (fall back to has_any_findings only when it is absent).
        unres = cr.get("has_unresolved_findings", cr.get("has_any_findings"))
        if unres is True:
            state = "findings"
        elif cr.get("status") == "completed" and unres is False:
            state = "clean"
        else:
            state = "none"
# Supervisor 2026-11-06 (#1957 held the merge slot 60+ min): the bot now finishes with status completed but
# has_unresolved_findings null; its receipt comment for the exact commit is then the clean signal.
if state == "none":
    for blk in data.split("codex-review-receipt:v1")[1:]:
        m2 = re.search(r"Reviewed commit:\*\*\s*`([0-9a-f]{7,40})`", blk)
        if m2 and sha.startswith(m2.group(1)) and "find any major issues" in blk.split("codex-review-state:v1")[0]:
            state = "clean"
print(state)' "$2"
}

review_state() { # pr sha -> "PASS <url>" | "CHANGES <url>" | "none" | "error" (latest independent marker for the exact sha)
  local result
  if result=$(python3 "$D/sup/review-evidence.py" --state "$S" --pr "$1" --head "$2"); then
    printf '%s\n' "$result"
  else echo error; fi
}

codeql_state() { # sha -> "<run id> <status> <codeql job conclusion>" of the newest dispatched Security Scans run, or "none"
  local run
  run=$(gh api "repos/$R/actions/runs?head_sha=$1&event=workflow_dispatch&per_page=50" \
    --jq '[.workflow_runs[] | select(.name == "Security Scans")] | sort_by(.created_at) | last | if . == null then "" else "\(.id) \(.status)" end')
  [ -z "$run" ] && { echo none; return; }
  set -- $run
  echo "$1 $2 $(gh api "repos/$R/actions/runs/$1/jobs" --jq '[.jobs[] | select(.name == "CodeQL")] | first | .conclusion // "pending"')"
}

merge_check_evidence() { # exact head, failed TSV rows -> bounded failure logs
  local head=$1 bad=$2 name status conclusion url id logs cmd fetched=0
  local fetch_args=()
  echo "Merge gate failures on exact head $head:"
  while IFS=$'\t' read -r name status conclusion url; do
    [ -n "$name" ] || continue
    printf '%s\n' "## $name $conclusion $url"
    cmd=""
    if [[ "$url" =~ ^https://github.com/$R/actions/runs/[0-9]+/job/([0-9]+) ]]; then
      id=${BASH_REMATCH[1]}; cmd="gh run view -R $R --job $id --log-failed"
      fetch_args=(--job "$id")
    elif [[ "$url" =~ ^https://github.com/$R/actions/runs/([0-9]+) ]]; then
      id=${BASH_REMATCH[1]}; cmd="gh run view -R $R $id --log-failed"
      fetch_args=("$id")
    else
      echo "Failure logs unavailable from this provider; inspect $url and reproduce the failed check's workflow command on $head."
      continue
    fi
    if [ "$fetched" -ge 4 ]; then
      printf '%s\n' "Failure logs unavailable in bounded collection; retrieve with: $cmd"
      continue
    fi
    fetched=$((fetched+1))
    logs=$(timeout --kill-after=5 30 gh run view -R "$R" "${fetch_args[@]}" --log-failed 2>&1)
    if [ "$?" != 0 ] || [ -z "$logs" ]; then
      printf '%s\n' "Failure logs unavailable; retrieve with: $cmd" "$logs" | tail -80
    else
      printf '%s\n' "$logs" | tail -160
      printf '%s\n' "Full failure logs: $cmd (reproduce the failing step command from these logs on $head)."
    fi
  done <<< "$bad"
}

merge_gate() { # pr branch
  local pr=$1 br bs q id st cq info
  # Read branch and sha together, fresh; a transient API failure must never dispatch on the wrong ref (it once hit main).
  info=$(gh pr view "$pr" -R "$R" --json headRefName,headRefOid --jq '"\(.headRefName) \(.headRefOid)"' 2>/dev/null)
  br=${info%% *}; GATE_SHA=${info##* }
  if [ -z "$br" ] || [ -z "$GATE_SHA" ] || [ "$br" = "$info" ] || [ "$br" = main ]; then log "PR #$pr gate: could not read head branch/sha; retrying next tick"; return 1; fi
  # deep review 2026-11-08 (TOCTOU): every local check below runs on EXACTLY GATE_SHA, never on a checkout taken minutes earlier.
  git -C "$W/repo" fetch -q origin "+refs/heads/$br:refs/remotes/origin/$br" main 2>/dev/null && git -C "$W/repo" reset -q --hard "$GATE_SHA" 2>/dev/null \
    && [ "$(git -C "$W/repo" rev-parse HEAD 2>/dev/null)" = "$GATE_SHA" ] || { log "PR #$pr gate: could not check out exact head ${GATE_SHA:0:8}; retrying next tick"; return 1; }
  # Deterministic plan gates apply to queue/EXT merges too, once separately installed.

  local paths=() path task=${BALOOT_TASK:-port-aqar-autopilot-r26}
  # deep review 2026-11-08: gh pr view --json files stops at 100 files; take the full list from the exact-head checkout
  mapfile -t paths < <(git -C "$W/repo" diff --name-only origin/main...HEAD 2>/dev/null)
  [ "${#paths[@]}" -gt 0 ] || { log "PR #$pr merge held: changed paths unavailable"; return 1; }
  # Supervisor 2026-11-07: an owner pre-approval of an EXACT .github diff is honoured only while the PR's .github diff is
  # byte-identical to the approved one: baloot-state/owner-approved-github-<pr> holds "<sha256 of git diff --full-index origin/main...HEAD -- .github> <approval link>", written ONLY by sup/approve-github.sh (lesson 94).
  local _ghok=""
  if [ -s "$S/owner-approved-github-$pr" ] && [ -d "$W/repo" ] && [ "$(wc -w < "$S/owner-approved-github-$pr")" = 3 ] && ! grep -q REBASED_FROM "$S/owner-approved-github-$pr"; then
    local _want _have
    _want=$(awk '{print $1; exit}' "$S/owner-approved-github-$pr")
    # deep review 2026-11-08: patch-id ignores whitespace (YAML indentation is semantic); approvals bind the sha256 of the exact diff bytes
    _have=$(git -C "$W/repo" diff --full-index origin/main...HEAD -- .github | sha256sum | cut -d" " -f1)
    # Lesson 214: only a lesson-213 approval (link "ledger:<ts>" of an OWNER chat line) counts; older GitHub-comment links do not.
    # Lesson 217: the approval binds the exact head too (3rd field = full head sha written by approve-github.sh); an identical .github
    # diff on a later head is NOT approved (no carry-forward, lesson 216).
    case "$(awk '{print $2; exit}' "$S/owner-approved-github-$pr")" in ledger:20*)
      # Lesson 218: the merge gate re-validates the referenced ledger line itself (the record file alone is not trusted).
      if [ "$(awk '{print $3; exit}' "$S/owner-approved-github-$pr")" = "$GATE_SHA" ] && [ -n "$_want" ] && [ "$_want" = "$_have" ] \
         && bash "$D/sup/ledger-approval-check.sh" "$pr" "$GATE_SHA" "$_have" "$(awk '{sub(/^ledger:/,"",$2); print $2; exit}' "$S/owner-approved-github-$pr")" >/dev/null 2>&1; then _ghok=1
      else log "PR #$pr: .github approval is for another head (lesson 217); not honoured"; fi ;;
      *) log "PR #$pr: .github approval file has no ledger: link (lesson 214); not honoured" ;; esac
  fi
  for path in "${paths[@]}"; do case "$path" in .github|.github/*) [ -n "$_ghok" ] && continue ;; esac
    # Lesson 219 (PRE_LAUNCH_MODE §5: a PR changing ANY review gate is owner-merged): all governance files are held, not only PRE_LAUNCH_MODE.md.
    case "$path" in .github|.github/*|docs/rules|docs/rules/*|production/secrets|production/secrets/*|docs/agents/*|.codex/*|AGENTS.md|CLAUDE.md) log "PR #$pr merge held: owner-reserved path $path"; return 1 ;; esac; done
  # Lesson 214 (PRE_LAUNCH_MODE §5/§7: the owner alone merges a PR that changes the pre-launch mode, its dates or a review gate): an AGENTS.md
  # diff that touches PRE_LAUNCH lines is held for the owner's own merge.
  if git -C "$W/repo" diff origin/main...HEAD -- AGENTS.md 2>/dev/null | grep -E '^[+-]' | grep -vE '^(\+\+\+|---)' | grep -q 'PRE_LAUNCH'; then
    log "PR #$pr merge held: AGENTS.md pre-launch lines change (owner merges, lesson 214)"; return 1; fi
  # Supervisor 2026-11-07 (root fix, #1676 re-ran the ~25 min full gate on every merge-slot tick for the same head): a PASS is
  # remembered per (PR head sha, origin/main sha). A new head or a moved main re-runs it; a failure is never cached.
  local _main_sha _gp
  _main_sha=$(git -C "$W/repo" rev-parse origin/main 2>/dev/null)
  _gp="$S/gatepass-$pr-$GATE_SHA-$_main_sha"
  # Owner 2026-11-08 «اعتمدها» (24h trial): while baloot-state/merge-ci-trial-until holds a future epoch, the merge slot skips the
  # local full gate for EVERY PR (it duplicated the GitHub run on the same Ready head). GitHub CI is authoritative: step 1b below
  # requires every reported check run on the exact head to succeed. Fix rounds keep the local gate. Expired or missing = old behaviour.
  local _trial=0
  local _tu; _tu=$(head -1 "$S/merge-ci-trial-until" 2>/dev/null)
  # deep review 2026-11-08: only a 10-digit epoch, in the future, at most 24h after the file was written
  # (24h trial branch removed 2026-11-11, plan v48 follow-up: superseded by the owner permanent decision 2026-11-09T15:57:53Z)
  # Lesson 114/223 (owner chat 2026-11-09T15:57:53Z «اعتمد التخطي الدائم», claude-ledger 2026-11-11T02:23:25Z; #1527 c6744629902 is context only): the trial is permanent while this decision file exists.
  local _perm=0; [ -s "$S/merge-gate-github-authoritative" ] && { _perm=1; _trial=1; }
  local _gmode="local full gate (devtools/gate.py) passed on this sha"
  if [ ! -e "$S/regate-$pr" ] && { [ -e "$S/github-ci-only-$pr" ] || [ "$_trial" = 1 ]; }; then
    # Owner exception (#1527 c6699296350): this PR's heavy lanes are judged by GitHub CI (required + every reported check on the
    # exact head, verified below/at merge); the local full gate is not re-run in the merge slot. Whitespace stays local.
    git -C "$W/repo" diff --check origin/main...HEAD > /dev/null || { log "PR #$pr merge held: git diff --check failed"; return 1; }
    log "PR #$pr gate: owner exception$([ "$_perm" = 1 ] && echo " (permanent, owner chat 2026-11-09T15:57:53Z, ledger)" || { [ "$_trial" = 1 ] && echo " (24h merge-slot trial)"; }) — heavy local gate skipped, GitHub CI on ${GATE_SHA:0:8} is authoritative"
    _gmode="local full gate SKIPPED ($([ "$_perm" = 1 ] && echo "owner permanent decision, owner chat 2026-11-09T15:57:53Z (claude-ledger)" || { [ "$_trial" = 1 ] && echo "owner 24h merge-slot trial, #1527 c6718698840" || echo "owner GitHub-CI exception #1527 c6699296350"; })); git diff --check passed; GitHub CI authoritative"
  elif [ ! -e "$S/regate-$pr" ] && [ -n "$_main_sha" ] && [ -e "$_gp" ]; then
    log "PR #$pr gate: local gate already passed on ${GATE_SHA:0:8} with main ${_main_sha:0:8}; not re-run"
    _gmode="local full gate passed earlier on this exact sha with main ${_main_sha:0:8} (cached)"
  else
    local _grc _ev="$W/gate-failure.log"
    python3 "$D/sup/merge_enforcement.py" regate --repo "$W/repo" --log "$W/enforce-regate.log"
    _grc=$?
    if [ "$_grc" != 0 ]; then
      # Only this invocation's output is evidence. gate.py prints its own current
      # exact-head summary; never select a previous summary from the run directory.
      { echo "Baloot local gate rc=$_grc on $GATE_SHA (main $_main_sha)."
        cat "$W/enforce-regate.log"; } > "$_ev"
      . "$D/gate-summary.sh"
      if [ "$_grc" = 75 ] || gate_only_infra "$W/enforce-regate.log"; then
        log "PR #$pr local gate infrastructure/capacity unavailable; non-counting re-gate, merge slot freed; evidence $_ev"
        send_back checks-infra "$_ev" "$GATE_SHA"; return 2
      fi
      log "PR #$pr merge held: Baloot local gate failed"
      send_back local-gate "$_ev" "$GATE_SHA"; return 1
    fi
    [ -n "$_main_sha" ] && touch "$_gp"
    python3 "$D/sup/record-gate-pass.py" --state "$S" --head "$GATE_SHA" --branch "$br" --log "$W/enforce-regate.log" --mode heavy || return 1
    rm -f "$S/regate-$pr"  # only a real local pass consumes an observed overlap
  fi
  python3 "$D/sup/merge_enforcement.py" candidate --pr "$pr" --repo "$W/repo" --state "$S" || return 1
  # Owner 2026-11-11 DAILY-POLISH P2 (lesson 300 deadlock: #1723/#1724 each held the other at merge time): a CONFLICT (exit 3) made ONLY of
  # other OPEN PRs whose hunks in every shared file are disjoint (no overlap, more than 3 lines apart, file identical at both merge bases)
  # is exempt here at merge time (sup/overlap-hunks.py, fail closed). Every other result holds exactly as before. The queue gate is unchanged.
  local _ov _orc _ex=""
  _ov=$(/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task "$task" --self-pr "$pr" "${paths[@]}" 2>&1); _orc=$?
  printf '%s\n' "$_ov"
  if [ "$_orc" != 0 ]; then
    if [ "$_orc" = 3 ] && _ex=$(printf '%s\n' "$_ov" | /usr/bin/python3 "$D/sup/overlap-hunks.py" "$W/repo" "$GATE_SHA" 2>&1); then
      log "PR #$pr gate: $_ex"
    else
      log "PR #$pr merge held: Baloot overlap check failed${_ex:+ (${_ex:0:200})}"; return 1
    fi
  fi
  # 2. Codex bot on this exact sha
  bs=$(bot_state "$pr" "$GATE_SHA"); local _botnote="finished on this sha with no unresolved findings (codex-review-state marker or receipt)"
  case "$bs" in
    none)
      if [ ! -e "$S/botreq-$GATE_SHA" ]; then
        gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq-$GATE_SHA"
        log "PR #$pr gate: Codex bot review requested on ${GATE_SHA:0:8}"
      elif [ ! -e "$S/botreq2-$GATE_SHA" ] && [ -n "$(find "$S/botreq-$GATE_SHA" -mmin +8)" ]; then
        # Supervisor 2026-10-25: the bot sometimes ends "completed" with no commit (no review). Ask once more, never skip it.
        gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq2-$GATE_SHA"
        log "PR #$pr gate: Codex bot silent 8 min on ${GATE_SHA:0:8}; review re-requested (lesson 87: measured p90 3.9 min)"
      elif [ -e "$S/botreq2-$GATE_SHA" ] && [ ! -e "$S/botreq3-$GATE_SHA" ] && [ -n "$(find "$S/botreq2-$GATE_SHA" -mmin +10)" ]; then
        gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && touch "$S/botreq3-$GATE_SHA"
        log "PR #$pr gate: Codex bot silent 10 min after re-request on ${GATE_SHA:0:8}; third request"
      elif [ -e "$S/botreq3-$GATE_SHA" ] && [ -n "$(find "$S/botreq3-$GATE_SHA" -mmin +15)" ] && [ ! -e "$S/botesc-$GATE_SHA" ]; then
        touch "$S/botesc-$GATE_SHA"; printf '%s bot %s\n' "$pr" "$W" > "$S/ESCALATE-botwait-$pr"
        log "PR #$pr gate: Codex bot still silent after re-request on ${GATE_SHA:0:8}; supervisor notified (not merged)"
      else log "PR #$pr gate: waiting for the Codex bot on ${GATE_SHA:0:8}"; fi
      return 1 ;;
    findings)
      # Owner rule 2026-11-05 (P2 after 3+ rounds): P2-only bot findings are deferred to a follow-up and resolved (sup/p2defer.sh).
      if bash "$D/sup/p2defer.sh" "$pr" "$GATE_SHA" >> "$D/sup/p2defer.log" 2>&1; then
        _botnote="findings on this sha were P2-only and deferred to a follow-up under the owner rule (see sup/p2defer.log)"
        log "PR #$pr gate: bot findings on ${GATE_SHA:0:8} are P2-only after 3+ rounds; deferred to follow-up and resolved (owner rule)"
      else
        { echo "The Codex bot reported findings on head $GATE_SHA (SUPERVISOR_RULES section 4 item 2). Fix them; the review threads hold the details."; } > "$W/bot-findings.txt"
        send_back review "$W/bot-findings.txt"; return 2
      fi ;;
  esac
  # 4. (Aqar-only, removed for Baloot by the supervisor 2026-11-07) Aqar's owner decision 2026-11-04 blocks merges on its NIGHTLY
  #    Security Scans run. Baloot has no such owner decision and no security-scans.yml on main (the API answered 404, which held #1676).
  #    Baloot merges rely on AGENTS: every required check from the live ruleset plus every other check reported on the exact head.
  # 1a. Independent review on THIS exact sha (Claude supervisor 2026-11-06, owner report on #1965/#1972: the receipt
  #     claimed "Independent review PASS" from the autopilot placeholder "VERDICT: APPROVE ... no Codex review run here").
  #     The only accepted evidence is the independent reviewer's line `Claude review PASS at head <GATE_SHA>`
  #     and no later CHANGES marker for the same sha. Otherwise wait; baloot-autoreview picks up the merge-slot head.
  local rv rvurl
  rv=$(review_state "$pr" "$GATE_SHA")
  rvurl=${rv#* }
  case "$rv" in
    "PASS "*) : ;;
    *) log "PR #$pr gate: no independent Claude review PASS on ${GATE_SHA:0:8} (${rv%% *}); waiting for the reviewer"; return 1 ;;
  esac
  # deep review 2026-11-08: a PASS line can be posted by anyone with the account; require the local record that only the review
  # collector (baloot-autoreview-cloud.sh -> sup/review.sh --mark) writes for this exact sha.
  awk -v p="$pr" -v h="$GATE_SHA" '$1==p && $2==h {f=1} END {exit !f}' "$S/sup-reviewed" 2>/dev/null \
    || { log "PR #$pr gate: review PASS line on ${GATE_SHA:0:8} has no local review record; waiting for the review collector"; return 1; }
  # Publish both collected decisions, the slot assessment and body record BEFORE
  # the final all-checks wait. A body edit starts edited-triggered workflows.
  if ! python3 "$D/sup/merge_record.py" --produce --state "$S" --repo "$W/repo" --pr "$pr" --head "$GATE_SHA"; then
    # Only an explicit emergency staged switch may bypass publication failure.
    if [ ! -e "$S/enforcement-plan-installed" ] && python3 - "$D/sup" "$S" <<'PYMODE'
import sys
sys.path.insert(0,sys.argv[1])
from merge_independent import completion_enforced
sys.exit(0 if not completion_enforced(sys.argv[2]) else 1)
PYMODE
    then log "CRIT UNENFORCED_MERGE_RECORD: emergency bypass for PR #$pr"
    else log "PR #$pr merge record publication failed; merge held"; return 1; fi
  fi
  # Supervisor 2026-11-08 (AGENTS "update the PR description to the final state before merge"; #1687 merged with a stale body):
  # prepend one final-state section per head before merging.
  if [ ! -e "$S/finalbody-$GATE_SHA" ]; then
    rm -f "$S/evidence-wait-$pr-$GATE_SHA"
    # single source for the final-state section (also used to backfill merged PRs): sup/final-state-body.sh
    if bash "$D/sup/final-state-body.sh" "$pr" "$GATE_SHA" >> "$LOG" 2>&1; then
      touch "$S/finalbody-$GATE_SHA"; log "PR #$pr description updated to the final state on ${GATE_SHA:0:8}"
    else
      log "PR #$pr merge held: final-state description update failed on ${GATE_SHA:0:8}"; return 1
    fi
  fi
  # A successful body edit is an asynchronous workflow trigger. Always yield
  # this tick, then fetch and judge newly reported runs on the next tick.
  if [ ! -e "$S/evidence-wait-$pr-$GATE_SHA" ]; then
    touch "$S/evidence-wait-$pr-$GATE_SHA"; return 1
  fi
  # 1b. Supervisor 2026-11-08 (root fix, owner report: #1684 merged with api-chaos-worker and api-idempotency-protocol-chaos
  #     FAILED on its head because only ruleset-required contexts were checked). AGENTS "Merge Gate" step 3: every check run
  #     reported on the exact head must have completed with success; skipped/neutral is accepted only for non-required checks;
  #     nothing may be queued or in progress. A failure sends the PR back with the failing checks as evidence.
  local _cr _bad _pending _total _ev2="$W/allchecks-failure.log" _cj
  # deep review 2026-11-08: judge per WORKFLOW (newest run per workflow+event, then its jobs), never by display name; a queued run
  # without jobs counts as pending. sup/checks-judge.sh exits non-zero when GitHub cannot be read (fail closed).
  _cr=$(R=$R bash "$D/sup/checks-judge.sh" "$GATE_SHA"); _cj=$?
  [ "$_cj" = 0 ] && [ -n "$_cr" ] || { log "PR #$pr merge held: checks unreadable on ${GATE_SHA:0:8} (rc=$_cj)"; return 1; }
  _total=$(printf '%s\n' "$_cr" | grep -c .)
  _pending=$(printf '%s\n' "$_cr" | awk -F'\t' 'NF && $2 != "completed"' | wc -l)
  [ "$_pending" = 0 ] || { log "PR #$pr gate: $_pending of $_total checks/workflow runs not completed on ${GATE_SHA:0:8}; waiting"; return 1; }
  _bad=$(printf '%s\n' "$_cr" | awk -F'\t' 'NF && $3 != "success" && $3 != "skipped" && $3 != "neutral"')
  if [ -n "$_bad" ]; then
    merge_check_evidence "$GATE_SHA" "$_bad" > "$_ev2"
    log "PR #$pr merge held: $(printf '%s\n' "$_bad" | wc -l) reported check(s) not successful on ${GATE_SHA:0:8}"
    send_back checks "$_ev2" "$GATE_SHA"; return 2
  fi
  # skipped/neutral never satisfies a required context; everything is completed here, so a missing/skipped required job is final
  local _rq _rqbad=""
  while IFS= read -r _rq; do
    [ -n "$_rq" ] || continue
    printf '%s\n' "$_cr" | awk -F'\t' -v n="$_rq" '(substr($1, length($1) - length(n) - 2) == " / " n) && $3 == "success" {f=1} END {exit !f}' || _rqbad="$_rqbad $_rq"
  done <<< "$(echo "$REQUIRED" | jq -r '.[]' 2>/dev/null)"
  if [ -n "$_rqbad" ]; then
    echo "Merge gate: required context(s) without a success on completed head ${GATE_SHA:0:8}:$_rqbad" > "$_ev2"
    log "PR #$pr merge held: required context(s) without success on ${GATE_SHA:0:8}:$_rqbad; sent back"
    send_back checks "$_ev2" "$GATE_SHA"; return 2
  fi
  # deep review 2026-11-08: current base compatibility, re-read here (the slot read it before a possibly long gate)
  local _ms _bh
  _ms=$(gh pr view "$pr" -R "$R" --json mergeable --jq .mergeable 2>/dev/null)
  [ "$_ms" = MERGEABLE ] || { log "PR #$pr gate: mergeable=$_ms on ${GATE_SHA:0:8}; waiting"; return 1; }
  _bh=$(gh api "repos/$R/compare/main...$GATE_SHA" --jq .behind_by 2>/dev/null || echo 1)
  [ "${_bh:-1}" = 0 ] || { log "PR #$pr gate: head ${GATE_SHA:0:8} is $_bh commit(s) behind main; the slot updates it first"; return 1; }
  local _okc _skc
  _okc=$(printf '%s\n' "$_cr" | awk -F'\t' '$3 == "success"' | wc -l); _skc=$(printf '%s\n' "$_cr" | awk -F'\t' '$3 == "skipped" || $3 == "neutral"' | wc -l)
  # 1. receipt on the exact sha (once)
  if [ ! -e "$S/receipt-$GATE_SHA" ]; then
    gh pr comment "$pr" -R "$R" --body "REVIEWER RECEIPT $GATE_SHA: PASS

| # | Baloot merge gate (AGENTS.md, docs/agents/REVIEW_REPAIR_MERGE.md "Merge Gate") | Result | Evidence |
|---|---|---|---|
| 1 | Independent non-author review (Claude cloud reviewer) on this exact sha | PASS | $rvurl |
| 2 | Codex bot on this sha; bot threads answered and resolved | PASS | $_botnote |
| 3 | Every required context of ruleset (live) succeeded on this sha: $(echo "$REQUIRED" | jq -r 'join(", ")' 2>/dev/null) | PASS | PR checks |
| 4 | Every other reported check run on this sha completed: $_okc success, $_skc skipped/neutral (non-required only), 0 failed, 0 running, of $_total | PASS | check-runs API on $GATE_SHA |
| 5 | Local Baloot gate | PASS | $_gmode |
| 6 | Mergeable and 0 commits behind main (re-checked just now); overlap check clear | PASS | mergeable=$_ms behind_by=$_bh |
| 7 | Squash merge bound to the head sha | next | sha=$GATE_SHA |

---
_Generated by [Claude Code](https://claude.ai/code)_" > /dev/null && touch "$S/receipt-$GATE_SHA"
    log "PR #$pr gate: all section 4 conditions met on ${GATE_SHA:0:8}; receipt posted"
  fi
  return 0
}
