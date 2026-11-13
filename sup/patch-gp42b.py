# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
A = '/home/khalid/work/baloot-autopilot3/'
p = A + 'gate-summary.sh'; s = open(p).read()
old = '''re-run python3 /home/khalid/work/codex-tasks/devtools/gate.py \\"\\$PWD\\" --base origin/main LAST."'''
assert s.count(old) == 1, 'rerun'
s = s.replace(old, '''re-run each command marked ### FAILED (heavy ones through bash /home/khalid/work/baloot-autopilot3/heavy.sh) LAST; do not run the full gate.py (the autopilot re-runs it right after you, lesson 42)."''')
open(p, 'w').write(s)
p = A + 'prep.sh'; s = open(p).read()
old = '''Run the local checks you can
(the Baloot local gate: python3 /home/khalid/work/codex-tasks/devtools/gate.py <worktree> --base origin/main).'''
assert s.count(old) == 1, 'adopt'
s = s.replace(old, '''Run focused local checks for what you changed
(the autopilot runs the full Baloot local gate after your commit; do not run gate.py yourself, lesson 42).''')
open(p, 'w').write(s)
print('ok')
