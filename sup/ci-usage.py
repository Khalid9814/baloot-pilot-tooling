#!/usr/bin/env python3
"""Summarise GitHub Actions runs (TSV: event, branch, workflow, started, updated, conclusion) by event, branch and workflow."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import collections, csv, datetime as d, sys
rows = list(csv.reader(open(sys.argv[1]), delimiter="\t"))
def mins(s, u):
    try:
        return max(0.0, (d.datetime.fromisoformat(u.replace("Z", "")) - d.datetime.fromisoformat(s.replace("Z", ""))).total_seconds() / 60)
    except Exception:
        return 0.0
for key, idx in (("event", [0]), ("branch", [1]), ("workflow", [2])):
    c = collections.defaultdict(lambda: [0, 0.0])
    for r in rows:
        k = " ".join(r[i] for i in idx); c[k][0] += 1; c[k][1] += mins(r[3], r[4])
    print(f"--- by {key} (runs, wall-minutes)")
    for k, v in sorted(c.items(), key=lambda x: -x[1][1])[:8]:
        print(f"{v[0]:4d} runs {v[1]:7.0f} min  {k[:70]}")
print("total runs", len(rows), "wall-min", round(sum(mins(r[3], r[4]) for r in rows)))
