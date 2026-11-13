# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/codex-tasks/devtools/gate.py"
s = open(p).read(); shutil.copy(p, p + f".bak-75.{int(time.time())}")
old = "    results = [run_spec(spec, repo, log_dir, i) for i, spec in enumerate(specs, 1)]\n"
new = ('    # Lesson 75 items 1+2 (owner 2026-11-09): area skip for mobile/docs-only changes, and exact-tree result cache.\n'
       '    import gate_speed\n'
       '    _skipped = gate_speed.area_skip(specs, changed, selection_error)\n'
       '    if _skipped:\n'
       '        print(f"SPEED: area skip marked {_skipped} server-side lane(s) NOT_APPLICABLE (mobile/docs-only change)", flush=True)\n'
       '    _tree = gate_speed.tree_sha(repo)\n'
       '    results = []\n'
       '    for i, spec in enumerate(specs, 1):\n'
       '        if gate_speed.cached_pass(_tree, spec):\n'
       '            print(f"SPEED: cached PASS on identical tree {_tree[:12]}: {spec.label}", flush=True)\n'
       '            results.append(CommandResult(spec, 0, 0.0, f"CACHED PASS (identical tree {_tree[:12]}, lesson 75)"))\n'
       '            continue\n'
       '        r = run_spec(spec, repo, log_dir, i)\n'
       '        gate_speed.record_pass(_tree, spec, r.exit_code)\n'
       '        results.append(r)\n')
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
