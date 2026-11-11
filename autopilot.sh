#!/bin/bash
# Baloot autopilot: one ready issue at a time -> Codex implements -> PR -> Codex review -> GitHub auto-merge.
# Runs from a systemd user timer. Uses the local ChatGPT login of the Codex CLI (subscription, no API key).
set -uo pipefail
# Baloot port: shadow by default, including this legacy issue runner.
BALOOT2_SHADOW=${BALOOT2_SHADOW:-1}
export BALOOT2_SHADOW
R=Khalid9814/baloot-platform
D=/home/khalid/work/baloot-autopilot3
LOG=$D/baloot-log.txt
MODEL=gpt-6.1-terra  # OWNER 2026-11-03: sol stopped, terra for all reviews
export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh  # disabled with prep.sh/baloot.sh (lessons 301, round-5 P2-21) until re-qualified
log() { echo "$(date -u +%FT%TZ) $*" >> "$LOG"; }
SHADOW_LOG=$LOG; export SHADOW_LOG
. "$D/sup/shadow.sh"

exec 9> "$D/.lock"
flock -n 9 || exit 0

# Kill switch: any open issue labelled autopilot:pause stops everything.
paused=$(gh issue list -R "$R" --label autopilot:pause --state open --json number --jq length) || { log "gh error"; exit 0; }
[ "$paused" != 0 ] && { log "paused"; exit 0; }

fail_issue() { # issue, label, message
  gh issue comment "$1" -R "$R" --body "$3" > /dev/null
  gh issue edit "$1" -R "$R" --remove-label autopilot:working --add-label "$2" > /dev/null
  log "issue #$1 -> $2"
}

# One task at a time. If the open autopilot PR has failed checks, close it and report.
open=$(gh pr list -R "$R" --label autopilot --state open --json number,headRefName,statusCheckRollup)
if [ "$(echo "$open" | jq length)" != 0 ]; then
  pr=$(echo "$open" | jq -r '.[0].number')
  issue=$(echo "$open" | jq -r '.[0].headRefName' | sed -n 's#^codex/issue-##p')
  if echo "$open" | jq -e '.[0].statusCheckRollup | any(.conclusion == "FAILURE")' > /dev/null; then
    gh pr close "$pr" -R "$R" --comment "Autopilot: checks failed; not merged." > /dev/null
    [ -n "$issue" ] && fail_issue "$issue" autopilot:failed "Autopilot: PR #$pr failed the checks and was closed without merging."
  else
    log "waiting for PR #$pr"
  fi
  exit 0
fi

n=$(gh issue list -R "$R" --label autopilot:ready --state open --json number --jq 'sort_by(.number) | .[0].number // empty')
[ -z "$n" ] && { log "no ready tasks"; exit 0; }

W=$(mktemp -d "$D/baloot-runs/issue-$n.XXXX")
log "start issue #$n in $W"
gh issue edit "$n" -R "$R" --remove-label autopilot:ready --add-label autopilot:working > /dev/null
gh repo clone "$R" "$W/repo" -- -q || { fail_issue "$n" autopilot:failed "Autopilot: clone failed."; exit 0; }
cd "$W/repo" || exit 0
git checkout -q -b "codex/issue-$n"
title=$(gh issue view "$n" -R "$R" --json title --jq .title)
body=$(gh issue view "$n" -R "$R" --json body --jq .body)

cat > "$W/task.md" <<EOF
You are working in the repository at $W/repo (branch codex/issue-$n). Read AGENTS.md first and follow it exactly.
Implement GitHub issue #$n: $title

$body

Run npm test and make sure it passes. Do not commit; leave the changes in the working tree. Finish with a two-line summary.
EOF
timeout 1800 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow autopilot --workspace "$W" --docs -- codex exec --skip-git-repo-check -m "$MODEL" -c model_reasoning_effort=medium \
  -s workspace-write -C "$W/repo" -o "$W/codex-out.md" - < "$W/task.md" > "$W/codex.log" 2>&1
rc=$?
if [ "$rc" != 0 ]; then fail_issue "$n" autopilot:failed "Autopilot: Codex stopped (exit $rc)."; exit 0; fi
if [ -z "$(git status --porcelain)" ]; then fail_issue "$n" autopilot:failed "Autopilot: Codex made no changes."; exit 0; fi
if ! npm test > "$W/test.log" 2>&1; then
  fail_issue "$n" autopilot:failed "Autopilot: tests fail locally after Codex; no PR opened."
  exit 0
fi
# Baloot port: run the repository gate and real changed-path overlap check before preparing a PR.
/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py "$W/repo" --base origin/main || { fail_issue "$n" autopilot:failed "Autopilot: Baloot gate failed; no PR opened."; exit 0; }
mapfile -t changed_paths < <({ git diff --name-only origin/main...HEAD; git diff --name-only; git ls-files --others --exclude-standard; } | sort -u)
/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task "${BALOOT_TASK:-autopilot-issue-$n}" "${changed_paths[@]}" || { fail_issue "$n" autopilot:failed "Autopilot: overlap check failed; no PR opened."; exit 0; }
if git status --porcelain | grep -q ' \.github/'; then
  fail_issue "$n" autopilot:failed "Autopilot: Codex touched .github/; refused."
  exit 0
fi

git add -A
git -c user.name="Baloot Autopilot (Codex)" -c user.email="200409231+Khalid9814@users.noreply.github.com" commit -q -m "$title (#$n)"
git push -q -u origin "codex/issue-$n" || { fail_issue "$n" autopilot:failed "Autopilot: push failed."; exit 0; }
summary=$(tail -c 1500 "$W/codex-out.md" 2>/dev/null)
pr_url=$(gh pr create -R "$R" --head "codex/issue-$n" --base main --label autopilot \
  --title "$title (#$n)" --body "Closes #$n

Implemented by Codex (autopilot).

$summary")
pr=${pr_url##*/}
log "issue #$n -> PR #$pr"

# Independent review pass by Codex (read-only) before enabling auto-merge.
git diff origin/main...HEAD > "$W/diff.patch"
cat > "$W/review.md" <<EOF
Review this pull request diff for issue #$n ("$title") against the issue text and AGENTS.md.
Issue text:
$body

The diff is in $W/diff.patch. Block only for real problems: wrong behaviour vs the issue, missing tests for required cases, changes outside the task, broken existing behaviour.
The FIRST line of your answer must be exactly "VERDICT: APPROVE" or "VERDICT: BLOCK", then short reasons.
EOF
timeout 900 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow autopilot-review --workspace "$W" --docs -- codex exec --skip-git-repo-check -m "$MODEL" -c model_reasoning_effort=medium \
  -s read-only -C "$W/repo" -o "$W/review-out.md" - < "$W/review.md" > "$W/review.log" 2>&1
verdict=$(head -1 "$W/review-out.md" 2>/dev/null | tr -d '\r')
gh pr comment "$pr" -R "$R" --body "Codex review:

$(head -c 3000 "$W/review-out.md" 2>/dev/null)" > /dev/null
if [ "$verdict" != "VERDICT: APPROVE" ]; then
  gh pr close "$pr" -R "$R" --comment "Autopilot: review did not approve; not merged." > /dev/null
  fail_issue "$n" autopilot:blocked "Autopilot: Codex review blocked PR #$pr ($verdict)."
  exit 0
fi
gh pr merge "$pr" -R "$R" --auto --squash --delete-branch > /dev/null && log "PR #$pr auto-merge on"
