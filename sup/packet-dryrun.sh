#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 135 (ROOTFIX6-A stopped SCOPE_UPDATE_REQUIRED three times: missing CI consumer, then the execution-plan/ci-parity registration):
# before the supervisor queues a hand-written packet, a read-only Codex dry run on fresh main lists every repository rule that would need
# a path outside EXPECTED_FILES. Usage: sup/packet-dryrun.sh <packet.md>
# Exit 0 = SCOPE_OK, 2 = SCOPE_GAPS, 1 = infrastructure/input failure (never a verdict).
set -uo pipefail
# source /home/khalid/work/baloot-autopilot3/sup/pilot-git.sh  # disabled with prep.sh/baloot.sh (lessons 301, round-5 P2-21) until re-qualified
pk=$1; D=${PILOT_ROOT:-/home/khalid/work/baloot-autopilot3}; base=${PILOT_REPO:-/home/khalid/work/baloot-platform}
S=${BALOOT_STATE:-$D/baloot-state}  # lesson 148: main-baseline/repo is rebuilt and may not exist
wt=$(mktemp -d /tmp/dryrun.XXXX) || exit 1
out=$wt.out; snapshot=$wt.packet; parsed=$wt.parsed
# The reviewer and the receipt hash must see the same bytes, even during a supervisor edit.
cp -- "$pk" "$snapshot" || exit 1
admitted_hash=$(bash "$D/sup/packet-hash.sh" "$snapshot") || exit 1
cleanup() {
  if [ "${_iso_clone:-0}" = 1 ]; then rm -rf "$wt"; else git -C "$base" worktree remove --force "$wt" > /dev/null 2>&1; fi
  rm -f "$snapshot" "$wt.prompt" "$wt.err" "$out" "$parsed"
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
  echo "the code the packet touches. Report required file changes under repository rules (CI consumers for new tests,"
  echo "registered workflows, pinning tests, size budgets, contract indexes, generated files, README gate)."
  echo 'Return ONLY one JSON object, without fences, preamble, verdict or extra fields:'
  echo '{"version":2,"complete":true,"blockers":[],"findings":[{"path":"repository/relative/file","action":"CHANGE","required_change":true,"rule":{"path":"AGENTS.md","line":1,"quote":"Exact full line(s) from the rule, starting at this 1-based line"},"reason":"Why this rule requires changing this file for this packet"}],"notes":["Other observations"]}'
  echo 'complete must be a JSON boolean. Set it true only after inspecting every required input and reference-census member. If any input cannot be read or inspection is unfinished, set complete=false and list the reasons in blockers. Never hide an inspection blocker in notes. Empty findings alone do not mean inspection completed.'
  echo 'Use empty arrays when appropriate. Every finding must have exactly those five fields; rule may be null.'
  echo 'action is CHANGE, READ or NONE. required_change is a JSON boolean: true only for a mandatory repository-rule change.'
  echo 'A scope gap can ONLY be an exact repository-relative file outside EXPECTED_FILES that a cited repository rule requires to CHANGE.'
  echo 'Read-only inputs (including external ledgers), absolute/external paths, unresolved root-fix paths, branch metadata and prose concerns are notes, never gaps.'
  echo 'Cite a repository rule with its exact full line(s), not a pilot policy or task packet. The pilot checks scope, action and citation itself.'
  echo "Known mechanical rule (lesson 181): if an EXPECTED_FILES path is listed in scripts/file-size-budget.baseline.json and the task shrinks it, npm run verify:file-size-budget fails with FILE_SIZE_BASELINE_NOT_RATCHETED unless scripts/file-size-budget.baseline.json (that entry only) is also in EXPECTED_FILES: report it as a gap."
  # Polish fix 1 (lesson 184): mechanical reference census. Every file that names an EXPECTED_FILES path (or its basename) in tests,
  # scripts, CI plans, workflows, registries or the size baseline is listed; the dry run must classify EACH one as in scope or as
  # "checked, no change needed" with a reason, so pinning tests and baselines are found before a run, not during it.
  echo; echo "## Reference census (mechanical; classify EVERY listed file in findings: mandatory change with rule citation, or NONE with reason)"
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
  echo; cat "$snapshot"; echo; echo "## Pilot rules given to every implementing agent (pilot-side, not in the repo):"; cat "$D/rules/library-docs.md"; echo; echo "## Open PRs and their changed files (record overlaps as notes; overlap alone does not require an out-of-scope file change)"; for _n in $(gh pr list -R Khalid9814/baloot-platform --state open --limit 50 --json number --jq ".[].number" 2>/dev/null); do echo "#$_n: $(gh pr view $_n -R Khalid9814/baloot-platform --json files --jq "[.files[].path]|join(\" \")" 2>/dev/null)"; done; } > "$wt.prompt"
for attempt in 1 2; do
  rm -f "$out" "$parsed"
  tool_rc=0
  timeout 1200 nice -n 15 python3 "$D/sup/isolate.py" --flow packet-dryrun --docs -- codex exec --skip-git-repo-check -m gpt-6.1-terra -c model_reasoning_effort=medium -s read-only -C "$wt" -o "$out" - < "$wt.prompt" > "$wt.err" 2>&1 || tool_rc=$?
  if [ "$tool_rc" = 0 ]; then
    verdict_rc=0
    python3 "$D/sup/packet_dryrun_verdict.py" "$snapshot" "$wt" "$out" > "$parsed" || verdict_rc=$?
    if [ "$verdict_rc" = 0 ] || [ "$verdict_rc" = 2 ]; then break; fi
  else
    echo "DRYRUN_INFRA_ERROR (codex exit $tool_rc, attempt $attempt):" >&2
    tail -15 "$wt.err" >&2
  fi
  if [ "$attempt" = 2 ]; then echo 'DRYRUN_INFRA_ERROR: no valid structured response after two attempts' >&2; exit 1; fi
  echo 'DRYRUN_INFRA_RETRY: retrying once' >&2
done
cmp -s -- "$pk" "$snapshot" || { echo 'DRYRUN_INPUT_CHANGED: rerun the corrected packet'; exit 1; }
verdict=SCOPE_OK
if [ "$verdict_rc" = 2 ]; then verdict=SCOPE_GAPS; fi
echo "$verdict"; cat "$parsed"
# Keep both parsed gaps and excluded notes in the report. Only OK reports may
# publish the hash-named admission receipt consumed by plan-next.
mkdir -p "$S/packet-dryrun" || exit 1
receipt=$(mktemp "$S/packet-dryrun/.receipt.XXXXXX") || exit 1
receipt_time=$(date -u +%FT%TZ)
{ printf '%s dry run %s\n' "$receipt_time" "$verdict"; cat "$parsed"; } > "$receipt" || { rm -f "$receipt"; exit 1; }
cmp -s -- "$pk" "$snapshot" || { rm -f "$receipt"; echo 'DRYRUN_INPUT_CHANGED: rerun the corrected packet'; exit 1; }
mv -- "$receipt" "$S/packet-dryrun/$admitted_hash" || exit 1
if [ "$verdict_rc" = 2 ]; then exit 2; fi
mkdir -p "$S/packet-ok" || exit 1
receipt=$(mktemp "$S/packet-ok/.receipt.XXXXXX") || exit 1
# Bind this invocation's complete report and checkout; never reread a competing report.
reviewed_base=$(git -C "$wt" rev-parse HEAD) || exit 1
python3 "$D/sup/packet_receipt.py" dryrun "$S" "$admitted_hash" "$snapshot" --report "$parsed" --reviewed-base "$reviewed_base" --issued-at "$receipt_time" > "$receipt" || { rm -f "$receipt"; exit 1; }
cmp -s -- "$pk" "$snapshot" || { rm -f "$receipt"; echo 'DRYRUN_INPUT_CHANGED: rerun the corrected packet'; exit 1; }
mv -- "$receipt" "$S/packet-ok/$admitted_hash" || exit 1
python3 "$D/sup/task_terminal.py" "$S" "$snapshot" || exit 1
exit 0
