# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json, subprocess, math, collections
import pathlib, sys
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from sup.engine.pilot_profile import load as load_pilot_profile
R = load_pilot_profile()['PILOT_PRODUCT_REPO']
START = datetime.strptime(sys.argv[1], "%Y-%m-%dT%H:%M:%SZ") if len(sys.argv) > 1 else datetime(2026, 11, 3, 21, 0, 0)
END = datetime.utcnow()
F = "%Y-%m-%dT%H:%M:%SZ"
def gh(path):
    try:
        out = subprocess.run(["gh", "api", "--paginate", "--slurp", path], capture_output=True,
                             encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RuntimeError("gh API response invalid") from exc
    if out.returncode:
        raise RuntimeError("gh API request failed")
    try:
        pages = json.loads(out.stdout)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise RuntimeError("gh API response invalid") from exc
    if not isinstance(pages, list):
        raise RuntimeError("gh API response invalid")
    return pages
runs = {}
t = START
while t < END:
    u = min(t + timedelta(hours=1), END)
    for page in gh(f"repos/{R}/actions/runs?per_page=100&created={t.strftime(F)}..{u.strftime(F)}"):
        for r in page.get("workflow_runs", []):
            runs[r["id"]] = r
    t = u
def jobs(r):
    res = []
    if r.get("conclusion") == "skipped":
        return r, res
    for page in gh(f"repos/{R}/actions/runs/{r['id']}/jobs?per_page=100&filter=all"):
        for job in page.get("jobs", []):
            s, c = job.get("started_at"), job.get("completed_at")
            if not s or not c:
                continue
            sec = (datetime.strptime(c, F) - datetime.strptime(s, F)).total_seconds()
            if sec <= 0 or job.get("conclusion") == "skipped":
                continue
            res.append((math.ceil(sec / 60), ",".join(job.get("labels") or []), job.get("runner_name") or ""))
    return r, res
by_wf = collections.Counter(); nwf = collections.Counter(); by_kind = collections.Counter(); total = 0
with ThreadPoolExecutor(12) as ex:
    for r, res in ex.map(jobs, runs.values()):
        nwf[r["name"]] += 1
        for m, labels, runner in res:
            l = labels.lower() + " " + runner.lower()
            kind = "ubicloud" if "ubicloud" in l else ("self-hosted" if "self-hosted" in l else "github-hosted")
            by_wf[r["name"]] += m; by_kind[kind] += m; total += m
print("window", START.strftime(F), "..", END.strftime(F), "runs", len(runs), "TOTAL_MIN", total)
print("by runner", dict(by_kind))
for k, v in by_wf.most_common(10):
    print(f"  {v:6d} min {nwf[k]:5d} runs  {k}")
