# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
g = "/home/khalid/work/codex-tasks/devtools/gate.py"
s = open(g).read(); shutil.copy(g, g + f".bak-86.{int(time.time())}")
old = '    gate_speed.write_baseline_out(results, head_sha)\n'
new = ('    gate_speed.write_baseline_out(results, head_sha)\n'
       '    gate_speed.record_stats(head_sha, results, _skipped)\n')
assert s.count(old) == 1
s = s.replace(old, new)
open(g, "w").write(s)
p = "/home/khalid/work/codex-tasks/devtools/gate_speed.py"
s = open(p).read(); shutil.copy(p, p + f".bak-86.{int(time.time())}")
s += '''

# ---- Lesson 86 (owner: keep the exact-tree cache and develop it with measurement) ------------------------------------------
STATS_FILE = Path(os.environ.get("BALOOT_GATE_STATS", "/home/khalid/work/baloot-autopilot3/baloot-state/gate-speed-stats.tsv"))


def record_stats(head_sha: str, results, area_skipped: int) -> None:
    """One TSV line per gate run: utc, host, head, steps, cached, cached_seconds_saved(est), area_skipped, preexisting, ran_seconds."""
    try:
        cached = [r for r in results if (r.output or "").startswith("CACHED PASS")]
        pre = [r for r in results if (r.output or "").startswith("PRE-EXISTING")]
        ran = sum(r.duration for r in results if r not in cached)
        saved = 0.0
        hist = _load_durations()
        for r in cached:
            saved += hist.get(r.spec.display or "", 0.0)
        for r in results:
            if r not in cached and not r.spec.not_applicable and r.exit_code == 0 and r.duration > 0:
                hist[r.spec.display or ""] = r.duration
        _save_durations(hist)
        line = "\\t".join([time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.environ.get("BALOOT_HOST", "khalidWorks"),
                          head_sha[:12], str(len(results)), str(len(cached)), f"{saved:.0f}", str(area_skipped), str(len(pre)), f"{ran:.0f}"])
        with STATS_FILE.open("a") as f:
            f.write(line + "\\n")
    except Exception:
        pass


_DUR = CACHE_DIR / "durations.json"


def _load_durations() -> dict:
    try:
        return _json.loads(_DUR.read_text())
    except Exception:
        return {}


def _save_durations(d: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _DUR.write_text(_json.dumps(d))
    except Exception:
        pass
'''
open(p, "w").write(s)
print("ok")
