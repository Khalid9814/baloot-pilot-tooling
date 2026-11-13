#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 237 (plan v50 postmerge_heavy_rule): the ONE executor of a POSTMERGE-HEAVY-<pr> check. Runs the full local gate on a clean
# detached worktree at the merge SHA on main and, only on a pass, archives the log and appends the post-merge-main row to
# baloot-state/heavy-gate-pass.tsv (utc, head=merge sha, branch=main, sha256, mode=post-merge-main, archived path).
# Lesson 246 (plan v52 review P2-1): installs were silent (errors ignored, flutter skipped when not on PATH, logs deleted), so the
# archived log could never prove them. Now: flutter PATH as prep.sh, every install must exit 0, each install's command + exit code
# + output is part of the ONE archived log, and the merge SHA must be the PR's GitHub mergeCommit.
# Usage: sup/postmerge-heavy.sh <pr> <merge-sha>   exit 0 = recorded pass
set -uo pipefail
pr=$1; sha=$2; repo=/home/khalid/work/baloot-platform; S=/home/khalid/work/baloot-autopilot3/baloot-state
tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
[[ "$pr" =~ ^[0-9]+$ && "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "usage: <pr> <full 40-hex merge sha>" >&2; exit 2; }
mc=$(gh pr view "$pr" -R Khalid9814/baloot-platform --json state,mergeCommit --jq 'select(.state=="MERGED") | .mergeCommit.oid' 2>/dev/null)
[ "$mc" = "$sha" ] || { echo "PR #$pr mergeCommit is '${mc:-none}', not $sha; refusing" >&2; exit 2; }
if [ -z "${FLUTTER_ROOT:-}" ]; then
  for _fr in "$HOME/development/flutter" "$HOME/flutter" /opt/flutter; do
    [ -x "$_fr/bin/flutter" ] && { export FLUTTER_ROOT="$_fr"; break; }
  done
fi
git -C "$repo" fetch -q origin main || exit 3
git -C "$repo" merge-base --is-ancestor "$sha" origin/main || { echo "$sha is not on origin/main" >&2; exit 2; }
wt=$(mktemp -d /tmp/postmerge-$pr.XXXX); keep_evidence=0
cleanup() {
  if [ "$keep_evidence" = 1 ]; then
    echo "evidence error: source worktree and logs retained at $wt" >&2
  else
    git -C "$repo" worktree remove --force "$wt/r" >/dev/null 2>&1; rm -rf "$wt"
  fi
}
trap cleanup EXIT
git -C "$repo" worktree add -q --detach "$wt/r" "$sha" || exit 3
L="$wt/postmerge.log"; rc=0; attempt=()
printf 'GATE IDENTITY head=%s base=%s tree=%s mode=post-merge-main\n' "$sha" "$(git -C "$wt/r" rev-parse "$sha~1")" "$(git -C "$wt/r" rev-parse HEAD^{tree})" > "$L"
: > "$wt/gate-commands.jsonl"
export BALOOT_GATE_MANIFEST="$wt/gate-execution.json"
# Participate in the PR gate's host-wide reservation before any heavy setup.
# Waiting has its own capacity budget, outside both setup and execution timers.
t0=$SECONDS; waited=0
while :; do
  for l in "${S%/baloot-state}/.gate.lock" $([ "${BALOOT_HEAVY_LOCKS:-1}" -ge 2 ] && echo "${S%/baloot-state}/.gate.lock.2"); do
    exec 6>"$l" || exit 3
    if flock -n 6; then break 2; fi
    exec 6>&-
  done
  [ "$waited" = 1 ] || echo '=== CAPACITY: postmerge queued for host heavy gate reservation' >> "$L"
  waited=1
  [ $((SECONDS - t0)) -lt 5400 ] || { echo 'postmerge capacity wait timed out; gate not started' >&2; exit 3; }
  sleep 5
done
# One deadline for all setup, including nested reinstall commands. Match the
# existing gate launcher cache preference and bounded network fetch policy.
setup_deadline=$((SECONDS + 900))
export NPM_CONFIG_PREFER_OFFLINE=true NPM_CONFIG_FETCH_TIMEOUT=60000 NPM_CONFIG_FETCH_RETRIES=2
export NPM_CONFIG_AUDIT=false NPM_CONFIG_FUND=false
step() {  # step <label> <dir> <cmd...>: runs, records command + exit code + output in the archived log
  local label=$1 dir=$2; shift 2
  echo "=== INSTALL $label: (cd $dir && $*)" >> "$L"
  local remaining=$((setup_deadline - SECONDS)) r
  if [ "$remaining" -le 0 ]; then r=124
  else (cd "$wt/r/$dir" && timeout -k 5 "$remaining" "$@") >> "$L" 2>&1; r=$?; fi
  echo "=== INSTALL $label EXIT $r" >> "$L"
  python3 "$tools/gate_run_manifest.py" step "$wt/gate-commands.jsonl" "install $label: $*" "$r" "$L" || return 1
  return $r
}
step npm-root . npm ci --ignore-scripts --no-audit --no-fund || rc=10
[ "$rc" = 0 ] && { step npm-api apps/api npm ci --ignore-scripts || rc=11; }
if [ "$rc" = 0 ] && [ -f "$wt/r/apps/mobile/pubspec.yaml" ]; then
  # Reuse the affected-Dart resolver and its repository/Flutter/Dart pin checks.
  step flutter-sdk . python3 - "$tools" "$wt/r" "$wt/flutter-root" <<'PYSDK' || rc=12
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from gate_dart_inputs import pinned_flutter
sdk,_=pinned_flutter(Path(sys.argv[2]))
Path(sys.argv[3]).write_text(str(sdk))
print('validated Flutter SDK:',sdk)
PYSDK
  if [ "$rc" = 0 ]; then
    FLUTTER_ROOT=$(cat "$wt/flutter-root") || rc=12
    export FLUTTER_ROOT
    export PATH="$FLUTTER_ROOT/bin:$FLUTTER_ROOT/bin/cache/dart-sdk/bin:$PATH"
  fi
  [ "$rc" = 0 ] && { step flutter-pub-get apps/mobile timeout 600 flutter pub get --enforce-lockfile || rc=12; }
  if [ "$rc" = 0 ]; then
    export BALOOT_FLUTTER_OUTPUTS="$wt/flutter-outputs.json"
    python3 "$tools/gate_flutter_outputs.py" "$wt/r" "$BALOOT_FLUTTER_OUTPUTS" || rc=12
  fi
fi
if [ "$rc" = 0 ]; then
  attempt=(--attempt-pr "$pr")
  echo "=== GATE: gate.py --base $sha~1" >> "$L"
  python3 "$tools/gate_slot_run.py" -- timeout 5400 /usr/bin/python3 "$tools/gate.py" "$wt/r" --base "$sha~1" >> "$L" 2>&1; rc=$?
  echo "=== GATE EXIT $rc" >> "$L"
  python3 "$tools/gate_run_manifest.py" step "$wt/gate-commands.jsonl" gate.py "$rc" "$L" || rc=13
fi
if [ "${#attempt[@]}" = 0 ]; then
  echo "=== SETUP_FAILED rc=$rc; gate not started" >> "$L"
else
  echo "=== GATE_COMPLETED rc=$rc" >> "$L"
fi
if [ "$rc" = 0 ]; then
  python3 "$tools/gate_run_manifest.py" seal "$BALOOT_GATE_MANIFEST" "$wt/gate-commands.jsonl" "$L" "$wt/gate-run.json" "$sha" "$(git -C "$wt/r" rev-parse "$sha~1")" "$(git -C "$wt/r" rev-parse HEAD^{tree})" post-merge-main || rc=13
fi
h=$(sha256sum "$L" | cut -c1-64); a=$S/gate-logs/$h.log; mkdir -p "$S/gate-logs"
# Diagnosis of POSTMERGE-HEAVY-1714 (2026-11-11): gate.py writes its per-command logs (gate-<sha12>-logs/), report
# (gate-<sha12>.md) and summary next to the worktree, i.e. inside $wt, which the EXIT trap deletes; the archived log held only
# truncated excerpts, so the real error ("Cannot find module '.prisma/client/default'") was lost. Keep them under
# baloot-state/gate-logs/<sha256 of the archived log>/ before the trap runs.
if compgen -G "$wt/gate-*" > /dev/null; then
  keep_evidence=1
  mkdir -p "$S/gate-logs/$h" && cp -a "$wt"/gate-* "$S/gate-logs/$h/" || exit 4
  # Reconcile the complete source inventory and file hashes, including nested
  # per-command logs. A successful cp exit alone is not evidence of preservation.
  python3 - "$wt" "$S/gate-logs/$h" <<'PYARCHIVE' || exit 4
from pathlib import Path
import hashlib
import sys
source,dest=map(Path,sys.argv[1:])
def inventory(root,paths):
    result={}
    for path in paths:
        if path.is_symlink():raise ValueError('symlinked gate evidence')
        if path.is_dir():result[str(path.relative_to(root))]=None
        elif path.is_file():result[str(path.relative_to(root))]=hashlib.sha256(path.read_bytes()).hexdigest()
        else:raise ValueError('unsupported gate evidence type')
    return result
paths=[p for top in source.glob('gate-*') for p in [top,*top.rglob('*')] ]
a=inventory(source,paths); b=inventory(dest,dest.rglob('*'))
if not a or a!=b:raise ValueError('gate archive inventory/hash differs')
PYARCHIVE
  echo "gate per-command logs and report verified: $S/gate-logs/$h/" >&2
fi
python3 /home/khalid/work/baloot-autopilot3/sup/record-gate-pass.py --state "$S" --head "$sha" --branch main --log "$L" --manifest "$wt/gate-run.json" --mode post-merge-main "${attempt[@]}" --exit-code "$rc" || { keep_evidence=1; exit 4; }
keep_evidence=0
if [ "$rc" = 0 ]; then
  echo "POSTMERGE-HEAVY-$pr PASS at $sha (log $a)"; exit 0
fi
echo "POSTMERGE-HEAVY-$pr FAILED rc=$rc at $sha (log $a)"; exit 1
