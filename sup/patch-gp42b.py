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
