#!/bin/bash
# Lesson 144: the ONLY way to register an overlap stack. Usage: sup/add-stack.sh <pr1,pr2,...> <TASK1,TASK2,...> <#1527 comment URL>
# Writes devtools/overlap-stacks.json atomically, then validates it with overlapcheck's own loader (post_packet.stack_siblings);
# on any validation error the previous file is restored (overlapcheck fails closed for EVERY PR on a malformed file).
set -euo pipefail
prs=$1; tasks=$2; link=$3; F=/home/khalid/work/codex-tasks/devtools/overlap-stacks.json
cp "$F" "$F.bak-$$"
python3 - "$prs" "$tasks" "$link" <<'PY'
import json, os, sys
prs=[int(x) for x in sys.argv[1].split(",")]; tasks=[t for t in sys.argv[2].split(",") if t]; link=sys.argv[3]
F="/home/khalid/work/codex-tasks/devtools/overlap-stacks.json"; d=json.load(open(F))
hit=[s for s in d["stacks"] if s.get("prs")==prs]
if hit:
    hit[0]["tasks"]+= [t for t in tasks if t not in hit[0]["tasks"]]  # lesson 151: same PRs -> merge tasks (was silently skipped)
else:
    d["stacks"].append({"prs":prs,"tasks":tasks,"decision":link})
open(F+".tmp","w").write(json.dumps(d,indent=2)+"\n"); os.replace(F+".tmp",F)
PY
if (cd /home/khalid/work/codex-tasks/devtools && python3 -c "import post_packet as p; p.stack_siblings(None)"); then rm -f "$F.bak-$$"; echo "stack ok"; else mv "$F.bak-$$" "$F"; echo "INVALID stack entry; restored" >&2; exit 1; fi
