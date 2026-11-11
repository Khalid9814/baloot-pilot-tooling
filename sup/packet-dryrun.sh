#!/bin/bash
# Lesson 135 (ROOTFIX6-A stopped SCOPE_UPDATE_REQUIRED three times: missing CI consumer, then the execution-plan/ci-parity registration):
# before the supervisor queues a hand-written packet, a read-only Codex dry run on fresh main lists every repository rule that would need
# a path outside EXPECTED_FILES. Usage: sup/packet-dryrun.sh <packet.md>   -> prints the report; exit 0 = SCOPE_OK, 2 = SCOPE_GAPS.
set -uo pipefail
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh  # disabled with prep.sh/baloot.sh (lessons 301, round-5 P2-21) until re-qualified
pk=$1; D=/home/khalid/work/baloot-autopilot3; base=/home/khalid/work/baloot-platform  # lesson 148: main-baseline/repo is rebuilt and may not exist
wt=$(mktemp -d /tmp/dryrun.XXXX); out=$wt.out
git -C "$base" fetch -q origin main || exit 1
_iso_clone=0
if [ "$(cat "$D/baloot-state/isolation-mode" 2>/dev/null)" = enforce ]; then
  _iso_clone=1
  git clone -q --no-hardlinks --reference "$base" --dissociate "$base" "$wt" && git -C "$wt" checkout -q --detach origin/main || exit 1
else
  git -C "$base" worktree add -q --detach "$wt" origin/main || exit 1
fi
{ echo "READ-ONLY SCOPE DRY RUN. Do not edit anything. Below is a task packet. Read AGENTS.md, docs/agents/*.md, rules files and"
  echo "the code the packet touches. Decide whether the task can be completed WITHOUT touching any path outside EXPECTED_FILES,"
  echo "under every repository rule (CI consumers for new tests, registered workflows in scripts/ci-execution-plan.json / ci-parity.sh,"
  echo "pinning tests, file-size budgets, contract indexes, generated files, README gate). First line of your answer exactly"
  echo "SCOPE_OK or SCOPE_GAPS; then, for each gap: path | rule (file:line) | why."
  echo "Known mechanical rule (lesson 181): if an EXPECTED_FILES path is listed in scripts/file-size-budget.baseline.json and the task shrinks it, npm run verify:file-size-budget fails with FILE_SIZE_BASELINE_NOT_RATCHETED unless scripts/file-size-budget.baseline.json (that entry only) is also in EXPECTED_FILES: report it as a gap."
  # Polish fix 1 (lesson 184): mechanical reference census. Every file that names an EXPECTED_FILES path (or its basename) in tests,
  # scripts, CI plans, workflows, registries or the size baseline is listed; the dry run must classify EACH one as in scope or as
  # "checked, no change needed" with a reason, so pinning tests and baselines are found before a run, not during it.
  echo; echo "## Reference census (mechanical; classify EVERY listed file: needs a change -> SCOPE_GAP, or no change needed -> say why)"
  for _p in $(awk '/^EXPECTED_FILES/{on=1} on && /^[A-Z][A-Z_ -]*:/ && !/^EXPECTED_FILES/{exit} on' "$pk" | grep -oE '[A-Za-z0-9_.-]+(/[A-Za-z0-9_.*-]+)+\.[a-z]+' | grep -v '\*' | sort -u); do
    _b=$(basename "$_p")
    git -C "$wt" grep -l -F -e "$_p" -e "$_b" -- '*.test.*' '*.spec.*' 'scripts/**' '.github/**' '**/module.json' '**/AGENTS.md' 2>/dev/null | grep -vxF "$_p" | head -25 | sed "s|^|- $_p <- |"
  done
  echo; cat "$pk"; echo; echo "## Pilot rules given to every implementing agent (pilot-side, not in the repo):"; cat /home/khalid/work/baloot-autopilot3/rules/library-docs.md; echo; echo "## Open PRs and their changed files (lesson 141: name every open PR that touches an EXPECTED_FILES path as a gap: OVERLAP <pr> <path>)"; for _n in $(gh pr list -R Khalid9814/baloot-platform --state open --limit 50 --json number --jq ".[].number" 2>/dev/null); do echo "#$_n: $(gh pr view $_n -R Khalid9814/baloot-platform --json files --jq "[.files[].path]|join(\" \")" 2>/dev/null)"; done; } > "$wt.prompt"
timeout 1200 nice -n 15 python3 /home/khalid/work/baloot-autopilot3/sup/isolate.py --flow packet-dryrun --docs -- codex exec --skip-git-repo-check -m gpt-6.1-terra -c model_reasoning_effort=medium -s read-only -C "$wt" -o "$out" - < "$wt.prompt" > "$wt.err" 2>&1 || { echo "DRYRUN_TOOL_ERROR (codex exit $?):"; tail -15 "$wt.err"; }
if [ "$_iso_clone" = 1 ]; then rm -rf "$wt"; else git -C "$base" worktree remove --force "$wt" > /dev/null 2>&1; fi
cat "$out" 2>/dev/null
if head -1 "$out" 2>/dev/null | grep -q '^SCOPE_OK'; then mkdir -p "$D/baloot-state/packet-ok"; echo "$(date -u +%FT%TZ) dry run SCOPE_OK" > "$D/baloot-state/packet-ok/$(bash $D/sup/packet-hash.sh "$pk")"; exit 0; fi  # lesson 158 receipt
exit 2
