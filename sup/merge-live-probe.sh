#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor-only GET probe. All local writes go to a fresh /tmp directory.
# Usage: merge-live-probe.sh PR PRODUCT_REPO PILOT_STATE TASKS
set -euo pipefail
# Legacy positional diagnostics below cannot produce a rollout authority record.
# The explicit reviewed entry uses the actual single-use Task and Owner protocol.
if [ "${1:-}" = --rollout ]; then
  shift
  sup=$(dirname "$(readlink -f "$0")")
  exec python3 -B -c 'import sys; sys.path.insert(0,sys.argv.pop(1)); from health_parts.merge_rollout_cli import main; raise SystemExit(main())' "$sup" "$@"
fi
pr=$1; product_repo=$2; source_state=$3; source_tasks=$4
[[ "$pr" =~ ^[1-9][0-9]*$ ]] || exit 2
sup=$(dirname "$(readlink -f "$0")")
probe=$(mktemp -d "${TMPDIR:-/tmp}/sol-fix5-live-probe.XXXXXX")
real_gh=$(command -v gh)
mkdir "$probe/bin" "$probe/tasks"
export PROBE_REAL_GH="$real_gh" PROBE_WRITE_LOG="$probe/blocked.log"
cat > "$probe/bin/gh" <<'GUARD'
#!/bin/bash
# Permit only gh api GET. Reject fields/input and every mutation spelling.
[ "${1:-}" = api ] || { echo 'blocked non-api gh command' >> "$PROBE_WRITE_LOG"; exit 97; }
shift
args=("$@")
while [ "$#" -gt 0 ]; do
  case "$1" in
    --method|-X) shift; [ "${1:-}" = GET ] || { echo 'blocked method' >> "$PROBE_WRITE_LOG"; exit 97; } ;;
    --method=*|-X?*|--input*|-f*|-F*|--field*|--raw-field*) echo 'blocked write option' >> "$PROBE_WRITE_LOG"; exit 97 ;;
  esac
  shift
done
exec "$PROBE_REAL_GH" api "${args[@]}"
GUARD
chmod +x "$probe/bin/gh"
export PATH="$probe/bin:$PATH" PILOT_EVIDENCE_TASKS="$probe/tasks"
# Local clone never updates refs, objects, state or config in the source repo.
git -c core.hooksPath=/dev/null clone -q --shared --no-checkout "$product_repo" "$probe/repo"
origin=$(git -C "$product_repo" remote get-url origin)
git -C "$probe/repo" remote set-url origin "$origin"
python3 - "$sup" "$source_state" "$probe/state" "$source_tasks" "$probe/tasks" <<'PY'
import json,sys,shutil
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from merge_probe import copy_state
from plan_owner import CHAIN
copy_state(sys.argv[2],sys.argv[3])
source=Path(sys.argv[4]);target=Path(sys.argv[5])
for name in ('claude-ledger.md','owner-answers.chain.tsv','master-plan.json','plan-completions.tsv'):
    if (source/name).exists():shutil.copy2(source/name,target/name)
checkpoint=CHAIN.checkpoint_path(source/'owner-answers.chain.tsv')
if checkpoint.exists() or checkpoint.is_symlink():
    CHAIN.checkpoint_head(checkpoint)  # copy existing completed echo; never invent one
    shutil.copy2(checkpoint,target/'owner-answers.chain.tsv.checkpoint.json')
(target/'seed-plan.json').write_text(json.dumps(CHAIN.seed_plan((target/'owner-answers.chain.tsv').read_text())))
PY
export LEDGER="$probe/tasks/claude-ledger.md" OWNER_CHAIN="$probe/tasks/owner-answers.chain.tsv" OWNER_CHAIN_PLAN="$probe/tasks/seed-plan.json"
export OWNER_CHAIN_CHECKPOINT="$probe/tasks/owner-answers.chain.tsv.checkpoint.json"
export PILOT_PLAN="$probe/tasks/master-plan.json"
printf 'Probe inputs and write-block log: %s\n' "$probe"
# --dry-run runs producer -> writer -> merge_enforcement.py merge
# --require-completion, including Completion.merge_ready, in one local overlay.
python3 "$sup/merge_enforcement.py" merge --probe-evidence --require-completion --repo "$probe/repo" --state "$probe/state" --plan "$PILOT_PLAN" --pr "$pr"
[ ! -s "$PROBE_WRITE_LOG" ] || { echo 'Probe attempted a blocked GitHub write' >&2; exit 97; }
