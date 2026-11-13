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
ts = int(time.time())
p = B + "mergegate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-94.{ts}")
old = 'holds "<git patch-id --stable of git diff --full-index origin/main...HEAD -- .github> <approval link>".'
new = 'holds "<sha256 of git diff --full-index origin/main...HEAD -- .github> <approval link>", written ONLY by sup/approve-github.sh (lesson 94).'
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "SUPERVISOR.md"; s = open(p).read(); shutil.copy(p, p + f".bak-94.{ts}")
s += '''
## Recording an owner .github approval (lesson 94)
Never write baloot-state/owner-approved-github-<pr> by hand. Run `bash sup/approve-github.sh <pr> <approved-head-sha-prefix> <approval-comment-link>`: it checks the PR head, and writes the sha256 of the exact `.github` diff bytes (the format mergegate.sh compares). A patch-id is rejected (it ignores whitespace; YAML indentation is semantic). Quote that sha256 in the approval comment.
'''
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
94. **(2026-11-09, self-test FAIL "approval marker #1688 is not sha256") Owner .github approvals are recorded by one tool, in the format the merge gate checks.** The supervisor wrote the #1688 marker by hand with a git patch-id (an old format and a stale comment in mergegate.sh), while the gate compares the sha256 of the exact diff bytes, so the approved PR would have been held at merge. Only sup/approve-github.sh writes the marker (head check + sha256); SUPERVISOR.md and the mergegate comment say so; the self-test keeps checking the format.
'''
open(p, "w").write(s)
print("ok")
