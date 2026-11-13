# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/watchdog.py"
s = open(p).read()
shutil.copy(p, p + ".bak-prerev." + str(int(time.time())))
old = r'''re.search(rf"PR #{pr} sent back for fixing \(review\)", msg)))'''
new = r'''re.search(rf"PR #{pr} sent back for fixing \(review\)", msg) or re.search(rf"PR #{pr} pre-review blocked", msg)))  # lesson 64: pre-review BLOCK is a review cycle'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
