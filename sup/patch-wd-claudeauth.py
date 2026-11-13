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
