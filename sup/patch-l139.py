#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
D = "/home/khalid/work/baloot-autopilot3"; p = D + "/sup/light-gate-sync.sh"; b = open(p).read()
a = "codes=$(ls \"$S\"/github-ci-only-task-* 2>/dev/null | sed 's/.*github-ci-only-task-//')\n"
n = ('# Lesson 139 (#1693 = slice B2a ran the heavy local gate and timed out: the split created new TASK_CODEs and nobody wrote their\n'
     '# github-ci-only-task-<CODE> markers): the task PACKET is the source. Any queued or in-flight packet that declares\n'
     '# "LOCAL GATE: owner exception" gets its TASK_CODE marker here, before gate.sh reads it.\n'
     'for _pk in "$S"/priority-queue/*.md "$S"/dedicated-queue/*.md "$S"/priority-task.md "$S"/priority-task.inflight-*.md; do\n'
     '  [ -s "$_pk" ] || continue\n'
     '  grep -q "^LOCAL GATE: owner exception" "$_pk" || continue\n'
     '  _code=$(grep -m1 "^TASK_CODE:" "$_pk" | sed "s/^TASK_CODE:[[:space:]]*//" | tr -cd "A-Za-z0-9._-")\n'
     '  [ -n "$_code" ] && [ ! -e "$S/github-ci-only-task-$_code" ] || continue\n'
     '  echo "packet $(basename "$_pk") declares LOCAL GATE owner exception (#1527 c6699296350; lesson 139)" > "$S/github-ci-only-task-$_code"\n'
     '  echo "$(date -u +%FT%TZ) light-gate-sync: task $_code -> light gate (packet declares the owner exception)" >> /home/khalid/work/baloot-autopilot3/baloot-log.txt\n'
     'done\n' + a)
assert b.count(a) == 1
b = b.replace(a, n)
open(p + ".tmp", "w").write(b); os.chmod(p + ".tmp", 0o755); os.replace(p + ".tmp", p)
with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
139. **(2026-11-09 23:02Z, #1693 = CI-READY-2-P1B2A ran the heavy local gate and timed out although its packet says "light gate")**
    Class: the light-gate decision for new tasks lived in hand-written github-ci-only-task-<CODE> markers, so every split that minted new
    codes silently lost the owner exception (same class as lessons 109/110). Rule: the packet is the source — light-gate-sync writes the
    marker for every queued/in-flight packet that declares "LOCAL GATE: owner exception"; no-light-gate-codes still overrides.
""")
print("ok")
