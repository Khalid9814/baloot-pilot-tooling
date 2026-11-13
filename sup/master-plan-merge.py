#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-10: one complete plan to the last PR. Merges the planner parts into codex-tasks/master-plan.json in one global
# dependency order (priority: CI -> #780 -> v1.4 -> design -> admin -> app/release), resolves cross-part references, reports problems.
import json, collections, sys
D = "/home/khalid/work/codex-tasks/"
parts = ["master-plan-part1-ci-780.json", "master-plan-part2-v14-design.json", "master-plan-part3-admin.json", "master-plan-part4-app-release.json"]
slices, seen, dups = [], {}, []
owned = {}  # a row is planned by the first part that covers it (e.g. LR-119 is #780 = part 1); later parts' slices for it are dropped
for pi, p in enumerate(parts):
    data = json.load(open(D + p))
    data = data if isinstance(data, list) else data.get("slices", [])
    for k, s in enumerate(data):
        sid = s["slice_id"]; row = s.get("row")
        if sid in seen: dups.append(sid); continue
        if row and not str(row).startswith("OWN") and owned.get(row, pi) != pi: dups.append(sid + "(row " + str(row) + " owned by part " + str(owned[row] + 1) + ")"); continue
        if row: owned.setdefault(row, pi)
        s["_part"], s["_k"] = pi, k; seen[sid] = s; slices.append(s)
last_of_row = {}
for s in slices: last_of_row[s.get("row")] = s["slice_id"]
problems = collections.Counter(); deps = {}
for s in slices:
    out = []
    for d in s.get("depends_on") or []:
        d = str(d)
        if d.startswith("merged:"): continue
        x = d.split(":", 1)[1] if d.split(":", 1)[0] in ("row", "queued", "slice", "open_pr") else d
        if x in seen: out.append(x)
        elif x in last_of_row: out.append(last_of_row[x])
        elif d.startswith("queued:") or x.upper().startswith(("MOVE-ID", "ROOTFIX", "CI-READY", "FLAKY")): out.append("EXT:" + x)
        else: problems["unresolved dep"] += 1; out.append("EXT:" + x)
    deps[s["slice_id"]] = out
# global order: Kahn's algorithm, ties broken by (part priority, original position)
indeg = {k: sum(1 for d in v if not d.startswith("EXT:")) for k, v in deps.items()}
rev = collections.defaultdict(list)
for k, v in deps.items():
    for d in v:
        if not d.startswith("EXT:"): rev[d].append(k)
import heapq
h = [(seen[k]["_part"], seen[k]["_k"], k) for k, n in indeg.items() if n == 0]; heapq.heapify(h); order = []
while h:
    _, _, k = heapq.heappop(h); order.append(k)
    for n in rev[k]:
        indeg[n] -= 1
        if indeg[n] == 0: heapq.heappush(h, (seen[n]["_part"], seen[n]["_k"], n))
cyc = [k for k in deps if k not in set(order)]
plan = []
for i, k in enumerate(order + cyc, 1):
    s = dict(seen[k]); s["order"] = i; s["depends_on_resolved"] = deps[k]; s.pop("_part"); s.pop("_k"); plan.append(s)
json.dump(plan, open(D + "master-plan.json", "w"), ensure_ascii=False, indent=1)
c = collections.Counter(s.get("status") for s in plan); sz = collections.Counter(s.get("size") for s in plan)
gates = [(s["order"], s["slice_id"], s["owner_gate"]) for s in plan if s.get("owner_gate")]
print(json.dumps({"slices": len(plan), "status": c, "size": sz, "risk": collections.Counter(s.get("risk") for s in plan),
                  "owner_gates": len(gates), "duplicates_dropped": dups, "cycles": cyc, "problems": problems}, ensure_ascii=False))
for g in gates: print("GATE", g)
