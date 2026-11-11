#!/bin/bash
# Non-author qualification from a normal host shell. No GitHub or product writes.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
out=${1:?new evidence directory required}
[ ! -e "$out" ] || { echo "evidence directory must be new" >&2; exit 2; }
mkdir -p "$out"
[ "$(cat baloot-state/isolation-mode)" = shadow ] || { echo "expected rollout mode shadow" >&2; exit 2; }
trap '[ "$(cat baloot-state/isolation-mode)" = shadow ] || echo "ERROR: rollout mode changed" >&2' EXIT
nice -n 15 python3 -m unittest -v sup/tests/test_pilot_git.py sup/tests/test_launch_accounting.py sup/tests/test_missing_dependencies.py > "$out/regressions.log" 2>&1
nice -n 15 bash sup/probe-pilot-flows.sh > "$out/flows.log" 2>&1
for agent in Codex Claude; do
  if [ "$agent" = Claude ]; then model=sonnet; else model=gpt-6-luna; fi
  for kind in github-blocked context7; do
    nice -n 15 python3 sup/probe-position.py "$kind" --position-agent "$agent" --model "$model" --output "$out/$agent-$kind" > "$out/$agent-$kind.log" 2>&1
  done
done
[ "$(cat baloot-state/isolation-mode)" = shadow ]
echo "Round 4 qualification PASS: $out"
