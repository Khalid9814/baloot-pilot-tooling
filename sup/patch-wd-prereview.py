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
