# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
t = int(time.time())
# gate_speed.py: main-baseline support (lesson 85, Aqar transfer item 2)
p = "/home/khalid/work/codex-tasks/devtools/gate_speed.py"
s = open(p).read(); shutil.copy(p, p + f".bak-85.{t}")
s += '''

# ---- Lesson 85 (Aqar transfer item 2): repository-wide checks against a main baseline -------------------------------------
# sup/main-baseline.sh runs this same gate on a clean origin/main checkout every 3 h (same nm-cache, PostgreSQL, env) and stores
# {display: exit_code} in BASELINE_FILE. A step that FAILS on the PR but also FAILED on main with the identical command is
# pre-existing: it is reported as "PRE-EXISTING on main <sha8>" and does not fail the PR. A step that passes on main and fails
# on the PR still fails. Missing/old (> 12 h) baseline -> no relief (fail closed).
import json as _json
BASELINE_FILE = Path(os.environ.get("BALOOT_MAIN_BASELINE", "/home/khalid/work/baloot-autopilot3/baloot-state/main-baseline.json"))


def load_baseline() -> dict:
    try:
        d = _json.loads(BASELINE_FILE.read_text())
        if time.time() - float(d.get("created", 0)) > 12 * 3600:
            return {}
        return d
    except Exception:
        return {}


def preexisting_on_main(baseline: dict, spec, exit_code) -> str:
    if not baseline or exit_code in (0, None):
        return ""
    code = baseline.get("steps", {}).get(spec.display or "")
    if code not in (None, 0):
        return f"PRE-EXISTING on main {str(baseline.get('main_sha', ''))[:8]} (failed there with exit {code}; lesson 85)"
    return ""


def write_baseline_out(results, head_sha: str) -> None:
    out = os.environ.get("BALOOT_GATE_BASELINE_OUT")
    if not out:
        return
    steps = {}
    for r in results:
        if r.spec.not_applicable or r.spec.unavailable:
            continue
        steps[r.spec.display or ""] = r.exit_code
    Path(out).write_text(_json.dumps({"main_sha": head_sha, "created": time.time(), "steps": steps}, indent=1))
'''
open(p, "w").write(s)
# gate.py: apply baseline relief + write baseline when asked
g = "/home/khalid/work/codex-tasks/devtools/gate.py"
s = open(g).read(); shutil.copy(g, g + f".bak-85.{t}")
old = ('        r = run_spec(spec, repo, log_dir, i)\n'
       '        gate_speed.record_pass(_tree, spec, r.exit_code)\n'
       '        results.append(r)\n')
new = ('        r = run_spec(spec, repo, log_dir, i)\n'
       '        gate_speed.record_pass(_tree, spec, r.exit_code)\n'
       '        _pre = gate_speed.preexisting_on_main(_baseline, spec, r.exit_code)\n'
       '        if _pre:\n'
       '            print(f"SPEED: {_pre}: {spec.label}", flush=True)\n'
       '            r = CommandResult(spec, 0, r.duration, f"{_pre}\\n{r.output if hasattr(r, \'output\') else \'\'}")\n'
       '        results.append(r)\n'
       '    gate_speed.write_baseline_out(results, head_sha)\n')
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
old2 = '    _tree = gate_speed.tree_sha(repo)\n'
assert s.count(old2) == 1
s = s.replace(old2, old2 + '    _baseline = {} if os.environ.get("BALOOT_GATE_BASELINE_OUT") else gate_speed.load_baseline()\n')
open(g, "w").write(s)
print("ok")
