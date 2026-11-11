import shutil, time
p = "/home/khalid/work/baloot-autopilot3/watchdog.py"
s = open(p).read(); shutil.copy(p, p + f".bak-82.{int(time.time())}")
anchor = "# ---- R3: a PR cycling through fix rounds / repeated escalations\n"
assert s.count(anchor) == 1
add = '''# ---- R14 (lesson 82, Aqar transfer item 14): the claude CLI login. Cloud reviews and supervisor wakes depend on it; a lost
# login stopped Aqar's reviews and escalation pushes silently for 30 min. Fix: sudo -iu khalid; ~/.npm-global/bin/claude auth login
try:
    _ca = subprocess.run([os.path.expanduser("~/.npm-global/bin/claude"), "auth", "status"], capture_output=True, text=True, timeout=30)
    _logged = '"loggedIn": true' in (_ca.stdout or "")
except Exception as _e:  # noqa: BLE001 - any failure to read the status is itself the alert
    _logged = False
if not _logged:
    alerts["claude-auth"] = ("CRIT", "claude CLI is NOT logged in on khalidWorks: cloud reviews and supervisor wakes stop. Owner fix: sudo -iu khalid; ~/.npm-global/bin/claude auth login")

'''
s = s.replace(anchor, add + anchor)
if "\nimport subprocess" not in s and "import subprocess" not in s.split("\n\n")[0]:
    s = "import subprocess\n" + s
open(p, "w").write(s)
print("ok")
