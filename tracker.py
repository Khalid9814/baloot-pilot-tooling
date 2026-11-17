#!/usr/bin/env python3
"""Update the Issue #1476 launch tracker (owner approval 2026-10-23: bulk sync + update on every merge).

Done (tracker rule) = merged PR + independent REVIEWER RECEIPT PASS. A sliced item ("slice k/N") is done only when its
final slice is merged; until then it is in_progress. Never downgrades a row that is already done.

  tracker.py plan  <evidence.tsv>        -> print the planned row changes (no writes)
  tracker.py apply <evidence.tsv>        -> fetch, update, PATCH the issue body/comments (backups in runs/i1476/backup-*)
evidence.tsv columns: pr, merged date, merge sha, ids (A1-xx from the title), L2 ids, slice text, receipt sha|NONE, title
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json, re, subprocess, sys, time, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from sup.engine.pilot_profile import load as load_pilot_profile

R = load_pilot_profile()['PILOT_PRODUCT_REPO']
ISSUE = 1476
COMMENTS = [6161878715, 6161879250, 6161879671, 6161880063, 6161880479]
BASE = pathlib.Path("/home/khalid/work/baloot-autopilot3/runs/i1476")


def gh(*args, data=None):
    return subprocess.run(["gh", *args], input=data, capture_output=True, text=True, check=True).stdout


def load_parts():
    parts = {"body": json.loads(gh("api", f"repos/{R}/issues/{ISSUE}"))["body"]}
    for c in COMMENTS:
        parts[c] = json.loads(gh("api", f"repos/{R}/issues/comments/{c}"))["body"]
    return parts


def slice_of(text):
    m = re.search(r"slice\s*(\d+)\s*(?:/|of)\s*(\d+)", text, re.I)
    return (int(m.group(1)), int(m.group(2))) if m else None


def arch_complete(rid, prs):
    """Supervisor 2026-10-27 (owner-forwarded audit: A1-28/A1-30 shown done with slices remaining): an ARCH row is done
    only when no open PR carries its id AND the newest merged PR's evidence declares "Remaining slices: none".
    Slice arithmetic alone is not enough, because slice plans grow after the fact (e.g. "slice 2/2" then "slice 3 of 3")."""
    a1 = rid[len("ARCH-"):]
    pat = re.compile(re.escape(a1) + r"(?![0-9a-z])")
    try:
        titles = json.loads(gh("pr", "list", "-R", R, "--state", "open", "--limit", "200", "--json", "title"))
    except Exception:
        return False, "open-PR check failed"
    if any(pat.search(t["title"]) for t in titles):
        return False, "open PR still carries this item"
    last = max(p["pr"] for p in prs)
    try:
        files = json.loads(gh("api", f"repos/{R}/pulls/{last}/files?per_page=100"))
    except Exception:
        return False, "evidence lookup failed"
    for f in files:
        name = f["filename"]
        if name.startswith("delivery/evidence/") and name.endswith(".md") and f.get("status") != "removed":
            try:
                body = gh("api", f"repos/{R}/contents/{name}?ref=main", "-H", "Accept: application/vnd.github.raw")
            except Exception:
                continue
            if re.search(r"remaining slices\s*:\s*none", body, re.I):
                return True, ""
    return False, "completion not declared (evidence lacks 'Remaining slices: none')"


def plan(evidence):
    """id -> (status, cell text). ids come from the PR title and its "Item: A1-xx" line; slices from "slice k/N"."""
    by_id = {}
    for line in pathlib.Path(evidence).read_text().splitlines():
        f = line.split("\t")
        if len(f) < 8:
            continue
        pr, date, sha, ids, l2, sl, rec, title = f[:8]
        sl_t = tuple(int(x) for x in sl.split("/")) if re.fullmatch(r"\d+/\d+", sl or "") else None
        row_ids = [f"ARCH-{i}" for i in ids.split(",") if i] + [f"PLAN-{i}" for i in l2.split(",") if i]
        for rid in row_ids:
            by_id.setdefault(rid, []).append(dict(pr=int(pr), sha=sha, rec=rec, title=title, slice=sl_t))
    out = {}
    for rid, prs in by_id.items():
        prs.sort(key=lambda p: p["pr"])
        def ref(p):
            r = p["rec"]
            ev = f"؛ {r} PASS" if r.startswith("RECEIPT") else (("؛ independent review APPROVE " + r.split()[1]).replace(" ?", "") if r.startswith("REVIEW") else "؛ RECEIPT missing")
            return f"#{p['pr']} → {p['sha']}" + (f" slice {p['slice'][0]}/{p['slice'][1]}" if p["slice"] else "") + ev
        refs = "، ".join(ref(p) for p in prs)
        sliced = [p for p in prs if p["slice"]]
        n = max((p["slice"][1] for p in sliced), default=0)
        got = {p["slice"][0] for p in sliced}
        all_rec = all(p["rec"] != "NONE" for p in prs)
        if sliced and not set(range(1, n + 1)) <= got:
            out[rid] = ("in_progress", f"in_progress (slices {','.join(map(str, sorted(got)))} of {n} merged: {refs})")
        elif all_rec:
            ok, why = arch_complete(rid, prs) if rid.startswith("ARCH-") else (True, "")
            out[rid] = ("done", f"**done** ({refs})") if ok else ("in_progress", f"in_progress (merged slices, {why}: {refs})")
        else:
            out[rid] = ("in_progress", f"in_progress (merged, review receipt missing: {refs})")
    return out


ROW = re.compile(r"^\| (?P<id>[A-Z0-9][A-Za-z0-9-]*) \|(?P<a>[^|]*\|[^|]*\|[^|]*\|) (?P<status>[^|]*?) \|", re.M)


def status_word(cell):
    c = cell.strip().strip("*").lower()
    return "done" if c.startswith("done") or cell.strip().startswith("**done") else ("in_progress" if c.startswith("in_progress") else c)


def update(parts, changes):
    log = []
    for key, text in parts.items():
        def rep(m):
            rid = m.group("id")
            if rid not in changes or rid == "ID":
                return m.group(0)
            old = m.group("status")
            if status_word(old) == "done":
                return m.group(0)  # never downgrade or rewrite an existing done row
            new = changes[rid][1]
            if old.strip() == new:
                return m.group(0)
            log.append(f"{rid}: {old.strip()[:40]} -> {new[:90]}")
            return f"| {rid} |{m.group('a')} {new} |"
        parts[key] = ROW.sub(rep, text)
    # Recount the owner summary from every table row.
    counts = {}
    for key, text in parts.items():
        for m in ROW.finditer(text):
            if m.group("id") == "ID":
                continue
            w = status_word(m.group("status"))
            counts[w] = counts.get(w, 0) + 1
    total = sum(counts.values())
    prio = {}
    for key, text in parts.items():
        for m in re.finditer(r"^\| (?P<id>[A-Z0-9][A-Za-z0-9-]*) \|[^|]*\|[^|]*\| (?P<p>P[0-3]) \|", text, re.M):
            prio[m.group("p")] = prio.get(m.group("p"), 0) + 1
    parts["body"] = re.sub(r"الأولويات: P0 \d+، P1 \d+، P2 \d+، P3 \d+\.",
                           f"الأولويات: P0 {prio.get('P0', 0)}، P1 {prio.get('P1', 0)}، P2 {prio.get('P2', 0)}، P3 {prio.get('P3', 0)}.",
                           parts["body"], count=1)
    parts["body"] = re.sub(r"إجمالي الصفوف: \*\*\d+\*\*\. الحالات: `done` \d+، `in_progress` \d+، `todo` \d+\.",
                           f"إجمالي الصفوف: **{total}**. الحالات: `done` {counts.get('done', 0)}، `in_progress` {counts.get('in_progress', 0)}، `todo` {counts.get('todo', 0)}.",
                           parts["body"], count=1)
    return log, counts, total


def main():
    mode, evidence = sys.argv[1], sys.argv[2]
    changes = plan(evidence)
    parts = load_parts()
    before = dict(parts)
    log, counts, total = update(parts, changes)
    print("\n".join(log) or "no row changes")
    print(f"summary: total={total} {counts}")
    unmatched = [r for r in changes if not any(re.search(rf"^\| {re.escape(r)} \|", t, re.M) for t in before.values())]
    if unmatched:
        print("ids with no tracker row:", ", ".join(sorted(unmatched)))
    if mode != "apply" or not log:
        return
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    bdir = BASE / f"backup-{stamp}"; bdir.mkdir(parents=True, exist_ok=True)
    for key, text in before.items():
        (bdir / f"{key}.md").write_text(text)
    for key, text in parts.items():
        if text == before[key]:
            continue
        path = f"repos/{R}/issues/{ISSUE}" if key == "body" else f"repos/{R}/issues/comments/{key}"
        gh("api", "-X", "PATCH", path, "--input", "-", data=json.dumps({"body": text}))
        print(f"updated {key}")


if __name__ == "__main__":
    main()
