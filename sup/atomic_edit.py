#!/usr/bin/env python3
"""Atomic in-place edit of an autopilot script that KEEPS its mode (lesson 2026-11-04 22:08Z: os.replace of a new
file dropped +x on baloot.sh -> systemd 203/EXEC, merge slot down 19 min).
usage: atomic_edit.py FILE OLD_FILE NEW_FILE   (OLD/NEW are files holding the exact text to replace; OLD must occur once)
Runs `bash -n` on the result for .sh files and refuses to write on failure."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, shutil, subprocess, sys, tempfile
path, old_f, new_f = sys.argv[1:4]
old, new = open(old_f).read(), open(new_f).read()
src = open(path).read()
if src.count(old) != 1:
    sys.exit(f"refused: old text occurs {src.count(old)} times in {path}")
out = src.replace(old, new)
d = os.path.dirname(os.path.abspath(path))
fd, tmp = tempfile.mkstemp(dir=d, prefix='.atomic-')
with os.fdopen(fd, 'w') as f:
    f.write(out)
shutil.copymode(path, tmp)
if path.endswith('.sh') and subprocess.run(['bash', '-n', tmp]).returncode != 0:
    os.unlink(tmp); sys.exit('refused: bash -n failed')
os.replace(tmp, path)
print(f"ok: {path} (mode {oct(os.stat(path).st_mode & 0o777)})")
