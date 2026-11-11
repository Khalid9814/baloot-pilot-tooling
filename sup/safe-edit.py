#!/usr/bin/env python3
# Lesson 195: the ONLY way to patch a live pilot shell script (prep.sh, baloot.sh, gate.sh, sup/*.sh). A direct in-place edit with a quoting
# mistake broke prep.sh for ~1 min (every slot started then would run a syntax-broken snapshot). This writes to a temp file, runs bash -n on it,
# and only then atomically replaces the live file; on any error the live file is untouched.
# Usage: safe-edit.py <file> <old-file> <new-file>   (old/new contain the exact text to replace once)
import os, subprocess, sys, tempfile
# Isolation tooling needs atomic, validated creation as well as replacement.
if len(sys.argv) == 4 and sys.argv[1] == "--create":
    f, source = sys.argv[2:]
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(f)))
    try:
        with os.fdopen(fd, "wb") as out, open(source, "rb") as inp:
            out.write(inp.read())
        chk = [sys.executable, "-m", "py_compile", tmp] if f.endswith(".py") else ["bash", "-n", tmp]
        r = subprocess.run(chk, capture_output=True, text=True)
        if r.returncode:
            sys.exit("validation failed; live file untouched:\n" + r.stderr)
        os.chmod(tmp, 0o644)
        os.link(tmp, f)  # exclusive creation; never clobbers an existing live file
        print("ok created", f)
    finally:
        os.unlink(tmp)
    sys.exit(0)
f, old, new = sys.argv[1], open(sys.argv[2]).read(), open(sys.argv[3]).read()
s = open(f).read()
if s.count(old) != 1: sys.exit(f"old text occurs {s.count(old)} times in {f}; nothing changed")
t = s.replace(old, new, 1)
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(f))); os.write(fd, t.encode()); os.close(fd)
# Lesson 243: .py files are checked with py_compile (bash -n rejected valid Python and blocked watchdog.py edits).
chk = [sys.executable, "-m", "py_compile", tmp] if f.endswith(".py") else ["bash", "-n", tmp]
r = subprocess.run(chk, capture_output=True, text=True)
if r.returncode: os.unlink(tmp); sys.exit(chk[-2] + " check failed; live file untouched:\n" + r.stderr)
os.chmod(tmp, os.stat(f).st_mode); os.replace(tmp, f); print("ok", f)
