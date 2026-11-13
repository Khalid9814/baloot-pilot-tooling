#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 83 (Aqar transfer item 1, owner doc 2026-11-09): learn from "local gate passed, GitHub CI failed".
# Every 10 min: each FAILED pull_request workflow run on an autopilot PR head whose local FULL gate passed (heads are pushed only after
# the gate passed) is a local-vs-CI mismatch -> baloot-state/ESCALATE-cimismatch-<pr>-<sha8> with failed jobs/steps + first error
# lines. The supervisor closes the gap in the local gate (or records flaky/infra) in baloot-state/ci-feedback-learned.md.
# PRs on the owner CI-cost exception (github-ci-only-<pr>) never ran the heavy local gate: their CI failures are recorded as
# "ci-only failure" (normal fix work, not a mismatch).
set -u
D=/home/khalid/work/baloot-autopilot3; S=$D/baloot-state; R=Khalid9814/baloot-platform; LOG=$D/baloot-log.txt
SEEN=$D/sup/.ci-feedback-seen; touch "$SEEN"
while true; do
  gh run list -R $R --status failure --event pull_request --limit 60 \
    --json databaseId,attempt,headSha,headBranch,createdAt,workflowName \
    --jq '.[] | "\(.databaseId) \(.attempt) \(.headSha) \(.headBranch) \(.createdAt) \(.workflowName)"' 2>/dev/null |
  while read -r id att sha br created wf; do
    key="$id/$att"; grep -qxF "$key" "$SEEN" && continue
    case "$br" in codex/*|dependabot/*) ;; *) echo "$key" >> "$SEEN"; continue;; esac
    [ "$(date -u -d "$created" +%s 2>/dev/null || echo 0)" -lt $(( $(date +%s) - 21600 )) ] && { echo "$key" >> "$SEEN"; continue; }
    pr=$(gh pr list -R $R --head "$br" --state all --json number --jq '.[0].number' 2>/dev/null)
    [ -n "$pr" ] || { echo "$key" >> "$SEEN"; continue; }
    fails=$(gh api "repos/$R/actions/runs/$id/attempts/$att/jobs?per_page=100" --jq '.jobs[] | select(.conclusion=="failure") | "\(.name) :: \([.steps[]|select(.conclusion=="failure")|.name]|join(", "))"' 2>/dev/null)
    [ -z "$fails" ] && { echo "$key" >> "$SEEN"; continue; }
    # Lesson 212: the same failing job::step on >=2 OTHER PRs within 72h is a recurring CI defect class (e.g. lifecycle.test.mjs runner
    # hang: #1686 #1694 #1706 #1714), not this PR's code. Flag it to the supervisor at once (credit + one root-fix task), so no fix rounds are spent.
    _sig=$(printf '%s' "$fails" | head -1 | cut -c1-120); _cut=$(date -u -d '72 hours ago' +%FT%TZ)
    _others=$(grep -F "($wf): $_sig" "$LOG" 2>/dev/null | awk -v c="$_cut" '$1>=c' | grep -oE 'on #[0-9]+' | grep -vx "on #$pr" | sort -u | wc -l)
    if [ "${_others:-0}" -ge 2 ]; then
      _h=$(printf '%s' "$wf $_sig" | sha1sum | cut -c1-10)
      echo "$(date -u +%FT%TZ) ci-feedback: recurring CI defect on #$pr ${sha:0:8} ($wf): $_sig [also on $_others other PRs; sig $_h]" >> "$LOG"
      [ -e "$S/ESCALATE-cidefect-$pr-${sha:0:8}" ] || [ -e "$S/ESCALATE-cidefect-$pr-${sha:0:8}.handled" ] || \
        printf 'cidefect PR #%s head %s: %s (%s) also failed on %s other PRs in 72h (sig %s); run https://github.com/%s/actions/runs/%s attempt %s\nSupervisor: credit the PR (sup/env-credit.sh), controlled rerun if evidence supports it, and file ONE root-fix task for the defect class; then rename to .handled.\n' \
          "$pr" "$sha" "$_sig" "$wf" "$_others" "$_h" "$R" "$id" "$att" > "$S/ESCALATE-cidefect-$pr-${sha:0:8}"
    fi
    if [ -e "$S/github-ci-only-$pr" ]; then
      echo "$(date -u +%FT%TZ) ci-feedback: ci-only failure on #$pr ${sha:0:8} ($wf): $(printf '%s' "$fails" | head -1 | cut -c1-120)" >> "$LOG"
      echo "$key" >> "$SEEN"; continue
    fi
    errs=$(timeout 90 gh run view "$id" -R $R --attempt "$att" --log-failed 2>/dev/null | sed 's/^[^\t]*\t[^\t]*\t//' | grep -E -i 'error|fail|✗|×|expected|AssertionError' | grep -v -i 'ignore' | head -15 | cut -c1-240)
    if _ghs=$(bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh); then  # lesson 119
      echo "$(date -u +%FT%TZ) ci-feedback: #$pr ${sha:0:8} ($wf) failed during a GitHub outage ($_ghs): not escalated" >> "$LOG"
      echo "$key" >> "$SEEN"; continue
    fi
    f="$S/ESCALATE-cimismatch-$pr-${sha:0:8}"
    if [ ! -e "$f" ] && [ ! -e "$f.handled" ]; then
      { echo "cimismatch PR #$pr head $sha: GitHub '$wf' failed although the local gate passed this head (https://github.com/$R/actions/runs/$id attempt $att)"
        echo "Failed jobs :: steps:"; printf '%s\n' "$fails"
        echo "First error lines:"; printf '%s\n' "$errs"
        echo "Supervisor: (a) real gap -> close it in the local gate (devtools/gate.py, gate.sh) and record in baloot-state/ci-feedback-learned.md; (b) flaky/infra -> note it there; then rename to .handled."
      } > "$f"
      echo "$(date -u +%FT%TZ) ci-feedback: CI mismatch on #$pr ${sha:0:8} ($wf): $(printf '%s' "$fails" | head -1 | cut -c1-120)" >> "$LOG"
    fi
    echo "$key" >> "$SEEN"
  done
  sleep 600
done
