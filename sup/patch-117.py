# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os, re
B = "/home/khalid/work/baloot-autopilot3/"
# 1. tasks: 2,000 lines per PR (owner)
for fn in ("06-split-verify-platform-v2.md", "07-split-verify-seat-mapping.md"):
    p = B + "baloot-state/priority-queue/" + fn
    if os.path.exists(p):
        s = open(p).read().replace("at most ~1,000 lines", "at most 2,000 lines (owner 2026-11-09 «خلها 2000 حد اقصى»)").replace("This slice moves at most ~1,000 lines", "This slice moves at most 2,000 lines (owner 2026-11-09)")
        open(p, "w").write(s)
# 2. pr-size: a verified pure move counts its moved lines once, up to 2,000
p = B + "pr-size.py"; s = open(p).read(); shutil.copy(p, p + f".bak-117.{int(time.time())}")
old = "if FAIL < total <= HARD and not exempt:"
new = '''# Lesson 117 (owner 2026-11-09 «خلها 2000 حد اقصى»): a PURE MOVE (repo `scripts/verify-move-identity.mjs <base> HEAD` exits 0, i.e. zero
# LOGIC lines) is reviewed mechanically; its moved lines count once (added = deleted), up to 2,000 moved lines per PR.
if total > FAIL and not exempt and os.path.exists("scripts/verify-move-identity.mjs"):
    mv = subprocess.run(["node", "scripts/verify-move-identity.mjs", base, "HEAD"], capture_output=True, text=True)
    if mv.returncode == 0:
        moved = total // 2
        if moved <= 2000:
            print(f"pr-size: verified PURE MOVE (verify-move-identity exit 0): {moved} moved lines <= 2000 (owner 2026-11-09, lesson 117)")
            sys.exit(0)
        print(f"pr-size: verified pure move but {moved} moved lines > 2000 (owner limit). Split it: 'slice 1 of N'.")
        sys.exit(1)
''' + old
assert s.count(old) == 1
s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
117. **(2026-11-09, owner «خلها 2000 حد اقصى») Pure-move split PRs: up to 2,000 moved lines each.** pr-size.py runs the repo's verify-move-identity when a PR exceeds 1,000 counted lines; if it exits 0 (zero LOGIC), the moved lines count once and up to 2,000 are allowed; above that the PR is split ("slice k of N"). Any non-move change keeps the normal 1,000-line limit. The large verifier split tasks (SPLIT-VERIFY-*) move at most 2,000 lines per PR.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
