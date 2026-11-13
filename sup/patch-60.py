# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/gate.sh'
s = open(p).read()
old = '''    if [[ "$1" == *"/devtools/gate.py"* ]]; then'''
assert s.count(old) == 1
new = '''    # Lesson 60 (ESCALATE-1672: sknana got this gate.sh via ap3-sync but not the new devtools file, so every gate "failed" in 0 s
    # and the PR was counted and escalated): use gate_slot_run.py only when it exists on this host; otherwise the old direct run.
    if [[ "$1" == *"/devtools/gate.py"* ]] && [ -f /home/khalid/work/codex-tasks/devtools/gate_slot_run.py ]; then'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('60. (2026-11-08, ESCALATE-1672) A pilot change that spans two separately synced trees (baloot-autopilot3 and codex-tasks/devtools) must degrade safely when only one side has arrived: gate.sh uses gate_slot_run.py only if the file exists, and both trees are synced together.\n')
print('ok')
