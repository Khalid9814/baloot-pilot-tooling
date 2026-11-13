#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Non-author qualification from a normal host shell. No GitHub or product writes.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
state=${PILOT_ISOLATION_STATE:-$PWD/baloot-state}
out=${1:?new evidence directory required}
[ ! -e "$out" ] || { echo "evidence directory must be new" >&2; exit 2; }
mkdir -p "$out"
[ "$(cat "$state/isolation-mode")" = shadow ] || { echo "expected rollout mode shadow" >&2; exit 2; }
trap '[ "$(cat "$state/isolation-mode")" = shadow ] || echo "ERROR: rollout mode changed" >&2' EXIT
failed=0
run() {
  local name=$1 rc; shift
  if "$@" > "$out/$name.log" 2>&1; then rc=0; else rc=$?; failed=1; fi
  printf '%s\t%s\n' "$name" "$rc" | tee -a "$out/exits.tsv"
}
run regressions nice -n 15 python3 -m unittest -v sup/tests/test_pilot_git.py sup/tests/test_launch_accounting.py sup/tests/test_missing_dependencies.py
run flows nice -n 15 bash sup/probe-pilot-flows.sh
for agent in Codex Claude; do
  if [ "$agent" = Claude ]; then model=sonnet; else model=gpt-6-luna; fi
  for kind in github-blocked context7; do
    run "$agent-$kind" nice -n 15 python3 sup/probe-position.py "$kind" --position-agent "$agent" --model "$model" --output "$out/$agent-$kind"
  done
done
[ "$(cat "$state/isolation-mode")" = shadow ] || failed=1
if [ "$failed" = 0 ]; then echo "Round 4 qualification PASS: $out"; else echo "Round 4 qualification FAIL: $out" >&2; fi
exit "$failed"
