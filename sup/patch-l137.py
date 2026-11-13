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
D = "/home/khalid/work/baloot-autopilot3"; p = D + "/prep.sh"; b = open(p).read()
a1 = '[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && exit 0\n'
n1 = ('# Lesson 137 (2026-11-09: 4 supervisor tasks waited behind slot 6 while fix slots 1-5 idled): an idle fix slot may also release the\n'
      '# next supervisor priority-queue item (same lock, same gates, atomic mv); it never runs the autonomous roadmap CHOOSE.\n'
      '[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && ! ls "$S/priority-queue"/*.md > /dev/null 2>&1 && exit 0\n')
a2 = '  [ -n "$qn" ] && mv "$qn" "$S/priority-task.md" 2>/dev/null && log "priority queue: released $(basename "$qn")"\nfi\n'
n2 = a2 + '[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && exit 0  # lesson 137: fix slots never CHOOSE\n'
for a, n in ((a1, n1), (a2, n2)):
    assert b.count(a) == 1, a[:50]
    b = b.replace(a, n)
open(p + ".tmp", "w").write(b); os.chmod(p + ".tmp", os.stat(p).st_mode); os.replace(p + ".tmp", p)
with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
137. **(2026-11-09 22:40Z: SEC-SCANS-FIX-1, ROOTFIX6-B and LIB-CATALOG-1 waited in the priority queue while fix slots 1-5 were idle)**
    Class: only the queue slot (6) could release priority-queue items, so supervisor work was serialized behind one slot's long
    implementation. Rule: an idle fix slot may release the next priority-queue item (under the same choose lock, same GATE checks, atomic
    mv) and implement it; fix slots still never run the autonomous roadmap CHOOSE, and fixes keep precedence (the release happens only
    after the slot found nothing to fix or adopt).
""")
print("ok")
