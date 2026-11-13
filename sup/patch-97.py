# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-97.{int(time.time())}")
old = '''  gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py \\"$PWD\\" --base origin/main"
'''
new = '''  # Lesson 97 (#1665 self-triage: rul001-give-three.test.mjs ERR_MODULE_NOT_FOUND packages/rule-engine/dist/index.js): the workspace
  # packages are built before their tests in CI (build:rule-engine / build:game-protocol); the local gate must do the same, or every
  # affected-test bundle that imports a built package fails as a fake PR defect.
  for _bs in build:rule-engine build:game-protocol; do
    node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_bs" 2>/dev/null && gate_run "npm run -s $_bs"
  done
''' + old
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
97. **(2026-11-09, #1665 self-triage NEEDS SUPERVISOR) Failures that also fail on main, or that come from a missing build step, are not the PR's.** #1665's gate failed `test:verifier-targets` (the ci-parity lifecycle test needs every real-PostgreSQL lane to start; it fails on main f953e964 too) and an affected-test bundle that imported the unbuilt `packages/rule-engine/dist/index.js`. Root fixes: gate.sh now runs `build:rule-engine` and `build:game-protocol` before gate.py (as CI does), and the main baseline (lesson 85) marks main-wide failures PRE-EXISTING. The supervisor reclassified #1665's evidence as checks-infra (no code change, no fix round counted) and the gate re-runs. A self-triage that says a failure is outside EXPECTED_FILES should first compare it with baloot-state/main-baseline-failing.txt.
'''
open(p, "w").write(s)
print("ok")
