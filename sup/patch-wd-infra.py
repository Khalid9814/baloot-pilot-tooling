# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, shutil, time
p = "/home/khalid/work/baloot-autopilot3/watchdog.py"
s = open(p).read()
shutil.copy(p, p + ".bak-infra." + str(int(time.time())))
old = """    n24 = sum(1 for t in ts_ if mins(t) <= 24 * 60)
    if n24 < 5:
        continue
"""
new = """    n24 = sum(1 for t in ts_ if mins(t) <= 24 * 60)
    # lesson 61: an infra-only gate re-run (no Codex, no code change) is not a fix round; do not count it toward cycling
    infra = sum(1 for t, msg in events if mins(t) <= 24 * 60 and re.search(rf"PR #{pr}: last result was infrastructure-only", msg))
    n24 = max(0, n24 - infra)
    if n24 < 5:
        continue
"""
assert s.count(old) == 1
s = s.replace(old, new)
old2 = 'f"PR #{pr}: {n24} fix rounds in 24h ({rev} after independent-review CHANGES, {nochg} with no change, rest gate/env); "'
new2 = 'f"PR #{pr}: {n24} fix rounds in 24h ({rev} after independent-review CHANGES, {nochg} with no change, rest gate/env; {infra} infra-only re-runs not counted); "'
assert s.count(old2) == 1
s = s.replace(old2, new2)
open(p, "w").write(s)
print("ok")
