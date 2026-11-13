#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 182 (#1707 merge held 13:09Z: the overlap stack named the TASK FLAKY-FIX-1 but not its PR number, because the PR was opened
# by hand; lesson 149 relied on the supervisor remembering to re-register). Mechanical: for every overlap stack, every open PR whose
# title carries "(TASK)" for one of the stack's tasks is added to that stack's prs (via sup/add-stack.sh, the only writer, lesson 144).
set -uo pipefail
D=/home/khalid/work/baloot-autopilot3; R=Khalid9814/baloot-platform; F=/home/khalid/work/codex-tasks/devtools/overlap-stacks.json
open=$(gh pr list -R "$R" --state open --limit 200 --json number,title --jq '.[] | "\(.number)\t\(.title)"' 2>/dev/null) || exit 0
python3 - "$F" "$open" <<'PY' | while IFS=$'\t' read -r prs tasks link; do bash "$D/sup/add-stack.sh" "$prs" "$tasks" "$link" > /dev/null 2>&1 && echo "$(date -u +%FT%TZ) [stack-sync] stack $prs ($tasks) registered its open PR(s) (lesson 182)" >> "$D/baloot-log.txt"; done
import json, re, sys
d = json.load(open(sys.argv[1])); opened = [l.split("\t", 1) for l in sys.argv[2].splitlines() if "\t" in l]
for s in d["stacks"]:
    add = [int(n) for n, t in opened for task in s["tasks"] if f"({task})" in t and int(n) not in s["prs"]]
    if add:
        prs = sorted(set(s["prs"] + add))
        print(",".join(map(str, prs)) + "\t" + ",".join(s["tasks"]) + "\t" + s["decision"])
PY
exit 0
