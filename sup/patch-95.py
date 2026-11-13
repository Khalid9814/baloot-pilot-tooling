# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/codex-tasks/devtools/gate_speed.py"
s = open(p).read(); shutil.copy(p, p + f".bak-95.{int(time.time())}")
old = '''    if not baseline or exit_code in (0, None):
        return ""
    code = baseline.get("steps", {}).get(spec.display or "")'''
new = '''    if not baseline or exit_code in (0, None):
        return ""
    # Lesson 95: steps that judge the PR's OWN commits or diff (commit trailers, diff/whitespace checks) can never be
    # "pre-existing on main": main failing them says nothing about the PR. They always count.
    d = (spec.display or "").lower()
    if any(k in d for k in ("commit-trailers", "trailer", "diff --check", "git diff", "merge-base")):
        return ""
    code = baseline.get("steps", {}).get(spec.display or "")'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = "/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md"; s = open(p).read()
s += '''
95. **(2026-11-09, first main baseline: 3 steps failing on main f953e964, one of them gate.py commit-trailers) The main baseline never excuses a PR-specific step.** Steps that judge the PR's own commits or diff (commit trailers, git diff/whitespace checks, merge-base checks) always count, even when main's baseline run failed them; only repository-wide steps can be marked PRE-EXISTING. GitHub CI stays authoritative for everything.
'''
open(p, "w").write(s)
print("ok")
