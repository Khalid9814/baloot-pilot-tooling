#!/bin/bash
# Lesson 135 (ROOTFIX6-A stopped SCOPE_UPDATE_REQUIRED three times: missing CI consumer, then the execution-plan/ci-parity registration):
# before the supervisor queues a hand-written packet, a read-only Codex dry run on fresh main lists every repository rule that would need
# a path outside EXPECTED_FILES. Usage: sup/packet-dryrun.sh <packet.md>   -> prints the report; exit 0 = SCOPE_OK, 2 = SCOPE_GAPS.
set -uo pipefail
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh  # disabled with prep.sh/baloot.sh (lessons 301, round-5 P2-21) until re-qualified
pk=$1; D=${PILOT_ROOT:-/home/khalid/work/baloot-autopilot3}; base=${PILOT_REPO:-/home/khalid/work/baloot-platform}
S=${BALOOT_STATE:-$D/baloot-state}  # lesson 148: main-baseline/repo is rebuilt and may not exist
wt=$(mktemp -d /tmp/dryrun.XXXX) || exit 1
out=$wt.out; snapshot=$wt.packet
# The reviewer and the receipt hash must see the same bytes, even during a supervisor edit.
cp -- "$pk" "$snapshot" || exit 1
admitted_hash=$(bash "$D/sup/packet-hash.sh" "$snapshot") || exit 1
cleanup() {
  if [ "${_iso_clone:-0}" = 1 ]; then rm -rf "$wt"; else git -C "$base" worktree remove --force "$wt" > /dev/null 2>&1; fi
  rm -f "$snapshot" "$wt.prompt" "$wt.err" "$out"
}
trap cleanup EXIT
python3 "$D/sup/preparation_stage.py" "$S" dryrun-fetch 120 git -C "$base" fetch -q origin main || exit 1
_iso_clone=0
if [ "$(cat "$S/isolation-mode" 2>/dev/null)" = enforce ]; then
  _iso_clone=1
  timeout -k 5 180 git clone -q --no-hardlinks --reference "$base" --dissociate "$base" "$wt" && git -C "$wt" checkout -q --detach origin/main || exit 1
else
  python3 "$D/sup/preparation_stage.py" "$S" dryrun-worktree 120 git -C "$base" worktree add -q --detach "$wt" origin/main || exit 1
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
  python3 - "$D/sup" "$snapshot" "$wt" <<'PY'
import sys, subprocess
from pathlib import Path
sys.path.insert(0,sys.argv[1])
try:
    from agreement_producer import exact_files
    paths=exact_files(Path(sys.argv[2]).read_text())
    for path in sorted(paths):
        result=subprocess.run(['git','-C',sys.argv[3],'grep','-z','-l','-F','-e',path,'-e',Path(path).name,'--'],
                              capture_output=True)
        if result.returncode not in (0,1):raise OSError('Git reference inventory unreadable')
        for consumer in sorted(filter(None,result.stdout.decode().split('\0'))):
            if consumer!=path:print('- '+path+' <- '+consumer)
except (ImportError,OSError,ValueError,RuntimeError) as error:
    print('CENSUS_INCOMPLETE: '+str(error))
    print('No exhaustive census is certified. Resolve the missing inventory during this read-only review and report coverage explicitly.')
PY
  echo; cat "$snapshot"; echo; echo "## Pilot rules given to every implementing agent (pilot-side, not in the repo):"; cat "$D/rules/library-docs.md"; echo; echo "## Open PRs and their changed files (lesson 141: name every open PR that touches an EXPECTED_FILES path as a gap: OVERLAP <pr> <path>)"; for _n in $(gh pr list -R Khalid9814/baloot-platform --state open --limit 50 --json number --jq ".[].number" 2>/dev/null); do echo "#$_n: $(gh pr view $_n -R Khalid9814/baloot-platform --json files --jq "[.files[].path]|join(\" \")" 2>/dev/null)"; done; } > "$wt.prompt"
tool_rc=0
timeout 1200 nice -n 15 python3 "$D/sup/isolate.py" --flow packet-dryrun --docs -- codex exec --skip-git-repo-check -m gpt-6.1-terra -c model_reasoning_effort=medium -s read-only -C "$wt" -o "$out" - < "$wt.prompt" > "$wt.err" 2>&1 || tool_rc=$?
cat "$out" 2>/dev/null
if [ "$tool_rc" != 0 ]; then
  echo "DRYRUN_TOOL_ERROR (codex exit $tool_rc):"; tail -15 "$wt.err"; exit 2
fi
# Only one exact standalone verdict is permitted, on the first line, after successful completion.
if [ "$(head -1 "$out" 2>/dev/null)" != SCOPE_OK ] || [ "$(grep -Ec '^SCOPE_(OK|GAPS)$' "$out" 2>/dev/null)" != 1 ]; then exit 2; fi
cmp -s -- "$pk" "$snapshot" || { echo 'DRYRUN_INPUT_CHANGED: rerun the corrected packet'; exit 2; }
mkdir -p "$S/packet-ok" || exit 1
receipt=$(mktemp "$S/packet-ok/.receipt.XXXXXX") || exit 1
printf '%s dry run SCOPE_OK\n' "$(date -u +%FT%TZ)" > "$receipt" || { rm -f "$receipt"; exit 1; }
cmp -s -- "$pk" "$snapshot" || { rm -f "$receipt"; echo 'DRYRUN_INPUT_CHANGED: rerun the corrected packet'; exit 2; }
mv -- "$receipt" "$S/packet-ok/$admitted_hash" || exit 1
python3 "$D/sup/task_terminal.py" "$S" "$snapshot" || exit 1
exit 0
