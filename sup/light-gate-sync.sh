#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 110 (owner 2026-11-09 «كم مره تتكرر نفس المشكلة لازم تعالج من جذورها!»): the ONE place that decides which open PRs run the
# light local gate. Every reader (prep.sh, gate.sh, gate-summary.sh, mergegate.sh, guidance-check.py) only checks the PR marker
# baloot-state/github-ci-only-<pr>; this script makes that marker exist for every open PR that qualifies, whatever path created the PR
# (implementing run, split slice, dedicated slot, adoption, Dependabot). Run at the start of every prep and merge-slot tick and by the selftest.
# Qualifies: author app/dependabot (owner #1527 c6726573720), or a title carrying "(<TASK_CODE>)" of a github-ci-only-task-<TASK_CODE> marker.
# (Two local timeouts -> marker is written by gate-summary.sh at that moment, lesson 93.) Markers are never removed here.
set -euo pipefail
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
S=${BALOOT_STATE:-$A/baloot-state}
# Selftest supplies BALOOT_STATE; all of this writer's outputs follow it.
LOG=${BALOOT_LOG:-$S/light-gate-sync.log}
R=Khalid9814/baloot-platform
if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
  bash "$A/sup/decision-sync.sh" || exit 1
  exit 0
fi
# Lesson 139 (#1693 = slice B2a ran the heavy local gate and timed out: the split created new TASK_CODEs and nobody wrote their
# github-ci-only-task-<CODE> markers): the task PACKET is the source. Any queued or in-flight packet that declares
# "LOCAL GATE: owner exception" gets its TASK_CODE marker here, before gate.sh reads it.
for _pk in "$S"/priority-queue/*.md "$S"/dedicated-queue/*.md "$S"/priority-task.md "$S"/priority-task.inflight-*.md $(find "$S" -maxdepth 1 -name "priority-task.taken-*.md" -mmin -1440 2>/dev/null); do
  [ -s "$_pk" ] || continue
  # Lesson 234: an affirmative global answer to point (20) (OWNER chat LIGHT-GATE line) makes EVERY queued packet light-gated;
  # without it only packets declaring the exception were candidates (and those are then blocked below).
  _glob=0; grep -qE "^- 20[0-9-]+T[0-9:]+Z OWNER chat LIGHT-GATE Question: «[^»]*\(20a\)[^»]*» Answer verbatim: «(نعم|اعتمد|اعتمده|موافق|نعم اعتمده|نعم عمّمه|عمّمه)»" /home/khalid/work/codex-tasks/claude-ledger.md 2>/dev/null && _glob=1
  [ "$_glob" = 1 ] || grep -q "^LOCAL GATE: owner exception" "$_pk" || continue
  # Lesson 228: the owner's only light-gate answer is «نعم، وافقت حوّله خفيف والثقيل على CI فقط استثناء ل1558» (+ «بس فيه استثناء ل1558!»
  # 2026-11-08T08:14:54Z). A packet line citing #1527 c6699296350 is agent-posted (class (c)) and cannot widen it. Until the owner answers
  # OWN-PAST-CONFIRM point (20) in chat (recorded in the ledger as OWNER chat LIGHT-GATE), packets no longer create light-gate markers.
  grep -qE "^- 20[0-9-]+T[0-9:]+Z OWNER chat LIGHT-GATE Question: «[^»]*\(20a\)[^»]*» Answer verbatim: «(نعم|اعتمد|اعتمده|موافق|نعم اعتمده|نعم عمّمه|عمّمه)»" /home/khalid/work/codex-tasks/claude-ledger.md 2>/dev/null || continue   # lesson 231: anchored, affirmative only
  _code=$(grep -m1 "^TASK_CODE:" "$_pk" | sed "s/^TASK_CODE:[[:space:]]*//" | tr -cd "A-Za-z0-9._-")
  [ -n "$_code" ] && [ ! -e "$S/github-ci-only-task-$_code" ] || continue
  (
    exec 7> "$S/.claimlock.mutex"; flock -w 30 7 || exit 1
    { echo "packet $(basename "$_pk") declares LOCAL GATE owner exception (#1527 c6699296350; lesson 139)" > "$S/github-ci-only-task-$_code.tmp" && mv "$S/github-ci-only-task-$_code.tmp" "$S/github-ci-only-task-$_code" && PYTHONDONTWRITEBYTECODE=1 python3 -B "$A/sup/decision_inventory.py" publish-current "$S" --locked; } || exit 1
  ) || exit 1
  echo "$(date -u +%FT%TZ) light-gate-sync: task $_code -> light gate (packet declares the owner exception)" >> "$LOG"
done
codes=$(ls "$S"/github-ci-only-task-* 2>/dev/null | sed -e '/\.tmp$/d' -e 's/.*github-ci-only-task-//' || true)
gh pr list -R "$R" --state open --limit 200 --json number,title,author --jq '.[] | "\(.number)\t\(.author.login)\t\(.title)"' 2>/dev/null |
while IFS=$'\t' read -r n a t; do
  [ -e "$S/github-ci-only-$n" ] && continue
  # lesson 118: HIGH-risk task families listed in no-light-gate-codes never get the light gate
  _nl=0; for _c in $(cat "$S/no-light-gate-codes" 2>/dev/null); do case "$t" in *"($_c"*) _nl=1 ;; esac; done; [ "$_nl" = 1 ] && continue
  reason=""
  [ "$a" = "app/dependabot" ] && reason="owner chat 2026-11-08T20:16:37Z «اعتمد» (claude-ledger, lesson 231; Dependabot PRs)"
  for c in $codes; do case "$t" in *"($c)"*) reason="$(head -1 "$S/github-ci-only-task-$c") -> PR #$n" ;; esac; done
  # Lesson 236: an affirmative global (20a) LIGHT-GATE answer covers every open autopilot PR, not only queued packets.
  [ -z "$reason" ] && grep -qE "^- 20[0-9-]+T[0-9:]+Z OWNER chat LIGHT-GATE Question: «[^»]*\(20a\)[^»]*» Answer verbatim: «(نعم|اعتمد|اعتمده|موافق|نعم اعتمده|نعم عمّمه|عمّمه)»" /home/khalid/work/codex-tasks/claude-ledger.md 2>/dev/null && reason="owner global light-gate answer (20a) in claude-ledger -> PR #$n"
  [ -n "$reason" ] || continue
  (
    exec 7> "$S/.claimlock.mutex"; flock -w 30 7 || exit 1
    { echo "$reason (light-gate-sync, lesson 110)" > "$S/github-ci-only-$n.tmp" && mv "$S/github-ci-only-$n.tmp" "$S/github-ci-only-$n" && PYTHONDONTWRITEBYTECODE=1 python3 -B "$A/sup/decision_inventory.py" publish-current "$S" --locked; } || exit 1
  ) || exit 1
  echo "$(date -u +%FT%TZ) light-gate-sync: PR #$n -> light gate ($reason)" >> "$LOG"
done
bash "$A/sup/decision-sync.sh" || exit 1
exit 0
