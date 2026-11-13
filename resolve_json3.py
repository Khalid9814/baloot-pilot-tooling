#!/usr/bin/env python3
"""Structural 3-way merge for a conflicted JSON file in the git index (supervisor 2026-11-08, owner «اعتمدها»).

Usage: resolve_json3.py <path>   (run inside a repo with an unmerged <path>)
Reads stages :1 (base), :2 (ours), :3 (theirs). Objects merge key by key, lists of objects merge by a shared
identity key, lists of scalars merge as additions/removals. Anything both sides changed differently is a REAL
conflict: the file is left untouched and the script prints CONFLICT <json-path> and exits 1. Output is written
only when ours re-serialises byte-for-byte with the same json.dumps settings (no formatting churn); then it prints
RESOLVED and exits 0.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json, subprocess, sys

MISSING = object()
NUMBERS_OURS = "--numbers-ours" in sys.argv
ID_KEYS = ("id", "key", "operationId", "operation_id", "route", "path", "name", "slug", "file")


class Conflict(Exception):
    pass


def stage(n, path):
    r = subprocess.run(["git", "show", f":{n}:{path}"], capture_output=True)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


def id_key(*lists):
    items = [x for l in lists if isinstance(l, list) for x in l]
    if not items or not all(isinstance(x, dict) for x in items):
        return None
    extra = [k for k in items[0].keys() if (k.endswith(("_id", "Id", "_name", "_path"))) and k not in ID_KEYS]
    for k in list(ID_KEYS) + extra:
        vals = [x.get(k) for x in items]
        if all(isinstance(v, (str, int)) for v in vals):
            for l in lists:
                if isinstance(l, list):
                    ids = [x[k] for x in l]
                    if len(ids) != len(set(ids)):
                        break
            else:
                return k
    # Composite identity (e.g. state-machine transitions: machine_id + from + to + trigger).
    ident = ("machine_id", "from", "to", "trigger", "event", "name", "type", "path", "method")
    keys = [k for k in ident if all(isinstance(x.get(k), (str, int)) for x in items)]
    if len(keys) >= 2:
        ok = True
        for l in lists:
            if isinstance(l, list):
                tup = [tuple(x[k] for k in keys) for x in l]
                if len(tup) != len(set(tup)):
                    ok = False
        if ok:
            return tuple(keys)
    return None


def kv(x, k):
    return tuple(x[i] for i in k) if isinstance(k, tuple) else x[k]


def merge(b, o, t, p="$"):
    if o == t:
        return o
    if b == o:
        return t
    if b == t:
        return o
    if isinstance(o, dict) and isinstance(t, dict):
        bb = b if isinstance(b, dict) else {}
        out, deferred = {}, []
        for k in list(o.keys()) + [k for k in t.keys() if k not in o]:
            ov, tv = o.get(k, MISSING), t.get(k, MISSING)
            try:
                v = merge(bb.get(k, MISSING), ov, tv, f"{p}.{k}")
            except Conflict:
                # A derived count (key ending in count/total) that equals the length of exactly one sibling list on
                # BOTH sides is recomputed from the merged list.
                isnum = lambda x: isinstance(x, int) and not isinstance(x, bool)
                if isnum(ov) and isnum(tv) and k.lower().endswith(("count", "total")):
                    sib = [n for n in o if isinstance(o.get(n), list) and isinstance(t.get(n), list)
                           and len(o[n]) == ov and len(t[n]) == tv]
                    if len(sib) == 1:
                        deferred.append((k, sib[0])); out[k] = None; continue
                raise
            if v is not MISSING:
                out[k] = v
        for k, n in deferred:
            out[k] = len(out[n])
        return out
    if isinstance(o, list) and isinstance(t, list):
        bl = b if isinstance(b, list) else []
        k = id_key(bl, o, t)
        if k:
            bm = {kv(x, k): x for x in bl}; om = {kv(x, k): x for x in o}; tm = {kv(x, k): x for x in t}
            order = [kv(x, k) for x in o] + [kv(x, k) for x in t if kv(x, k) not in om]
            out = []
            for i in order:
                v = merge(bm.get(i, MISSING), om.get(i, MISSING), tm.get(i, MISSING), f"{p}[{k}={i}]")
                if v is not MISSING:
                    out.append(v)
            oids = [kv(x, k) for x in o]
            if len(oids) > 1 and oids == sorted(oids, key=str):
                out.sort(key=lambda x: str(kv(x, k)))
            return out
        if all(not isinstance(x, (dict, list)) for x in bl + o + t):
            hb = set(map(json.dumps, bl))
            rm = {x for x in hb if x not in set(map(json.dumps, o)) or x not in set(map(json.dumps, t))}
            out, seen = [], set()
            for x in o + t:
                j = json.dumps(x)
                if j in rm or j in seen:
                    continue
                seen.add(j); out.append(x)
            if o == sorted(o, key=json.dumps) and len(o) > 1:
                out.sort(key=json.dumps)
            return out
        raise Conflict(p)
    if o is MISSING or t is MISSING:
        raise Conflict(p + " (deleted on one side, changed on the other)")
    # Derived counters (COUNT_FILES only, --numbers-ours): keep ours; regen_generated recomputes them and the
    # generators' --check / contract tests prove the result.
    if NUMBERS_OURS and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (o, t)):
        return o
    raise Conflict(p)


def main():
    path = [a for a in sys.argv[1:] if not a.startswith("--")][0]
    bs, os_, ts = stage(1, path), stage(2, path), stage(3, path)
    if os_ is None or ts is None:
        print(f"CONFLICT {path}: missing side"); return 1
    try:
        b = json.loads(bs) if bs else {}
        o = json.loads(os_); t = json.loads(ts)
    except Exception as e:
        print(f"CONFLICT {path}: not JSON ({e})"); return 1
    indent = None
    for cand in (2, 4, "\t", None):
        for asc in (False, True):
            s = json.dumps(o, indent=cand, ensure_ascii=asc)
            if s == os_.rstrip("\n"):
                indent, ascii_ = cand, asc
                break
        else:
            continue
        break
    else:
        print(f"CONFLICT {path}: formatting not reproducible, leave to Codex"); return 1
    try:
        m = merge(b, o, t)
    except Conflict as c:
        print(f"CONFLICT {path} at {c}"); return 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(m, indent=indent, ensure_ascii=ascii_) + ("\n" if os_.endswith("\n") else ""))
    print(f"RESOLVED {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
