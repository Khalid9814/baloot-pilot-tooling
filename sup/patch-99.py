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
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-99.{int(time.time())}")
old = '''    if git diff --check "$_cb" HEAD >/dev/null 2>&1; then log "PR #$_cp light gate passed; heavy checks left to GitHub CI (owner exception)"; return 0; fi'''
new = '''    # Lesson 99: the light gate keeps the PR size rule (lesson 98); #1688 (10 workflows, 1,064 lines) passed the light gate without it.
    if ! python3 -B /home/khalid/work/baloot-autopilot3/pr-size.py "$_cb" >> "$W/gate.log" 2>&1; then
      echo "### FAILED: pr-size" >> "$W/gate.log"; log "PR #$_cp light gate failed (pr-size: split required)"; return 1
    fi
''' + old
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
99. **(2026-11-09, #1688 passed the light gate at 13:48Z right after lesson 98) Every gate path runs the size rule.** The light gate (github-ci-only PRs) ran only `git diff --check`, so the new size and workflow-count limit never applied to the very PR it was written for. The light gate now runs pr-size.py too; no gate path may skip a scope or size rule.
'''
open(p, "w").write(s)
print("ok")
