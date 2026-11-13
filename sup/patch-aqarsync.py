# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
ts = time.strftime("%H%M")
B = "/home/khalid/work/baloot-autopilot3/"
# 1) pr-size.py: Aqar soft limit (owner 2026-11-07 for Aqar; owner 2026-11-07 «صححها» for Baloot)
p = B + "pr-size.py"; s = open(p).read()
old = "if total > FAIL and not exempt:"
assert s.count(old) == 1
new = """# Ported from Aqar (owner 2026-11-07 PR-SIZE-SOFT; Baloot owner «صححها» 2026-11-07): above FAIL the size alone no longer blocks;
# the PR proceeds while every other check and the review pass, and is split only when review/CI findings require it. HARD stays a ceiling.
# Repository rules still apply on top (AGENTS/BRIEF: no file over 600 lines may grow; verify:file-size-budget in CI).
HARD = 2000
if FAIL < total <= HARD and not exempt:
    print(f"pr-size: SOFT LIMIT above {FAIL}: allowed while every other check and the review pass; state in the PR body why it is one concern. Split only if review/CI findings require it.")
    sys.exit(0)
if total > HARD and not exempt:"""
shutil.copy(p, p + ".bak-" + ts); open(p, "w").write(s.replace(old, new)); print("ok pr-size")
# 2) gate.sh: Aqar's fast test-protection checks run before the full Baloot gate
p = B + "gate.sh"; s = open(p).read()
old = '  gate_run "/usr/bin/python3 /home/khalid/work/codex-tasks/devtools/gate.py \\"$PWD\\" --base origin/main"\n'
assert s.count(old) == 1, "gate anchor"
new = '''  # Ported from Aqar gate (supervisor 2026-11-07): fast test-protection checks first (removed test titles, removed references,
  # kept-proof, PR size soft limit). diff-hygiene (blank lines) is not ported: no Baloot CI rule backs it.
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-tests.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-refs.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/proven-kept.py $base"
  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/pr-size.py $base"
''' + old
s = s.replace(old, new)
shutil.copy(p, p + ".bak-" + ts); open(p, "w").write(s); print("ok gate")
