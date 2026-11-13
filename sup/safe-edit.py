#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Lesson 195: the ONLY way to patch a live pilot shell script (prep.sh, baloot.sh, gate.sh, sup/*.sh). A direct in-place edit with a quoting
# mistake broke prep.sh for ~1 min (every slot started then would run a syntax-broken snapshot). This writes to a temp file, runs bash -n on it,
# and only then atomically replaces the live file; on any error the live file is untouched.
# Usage: safe-edit.py <file> <old-file> <new-file>   (old/new contain the exact text to replace once)
import fcntl, os, shlex, stat, subprocess, sys, tempfile

def validation(f, tmp):
    if f.endswith('.json'):
        return [sys.executable, '-m', 'json.tool', tmp]
    # Hooks and adapters often have no suffix. Interpret the final candidate's
    # shebang as data, selecting only our fixed validation interpreters.
    with open(tmp, 'rb') as source:
        first = source.readline().decode('utf-8')
    words = shlex.split(first[2:].strip()) if first.startswith('#!') else []
    if words and os.path.basename(words[0]) == 'env':
        words = words[1:]
        if words[:1] == ['-S']: words = words[1:]
    interpreter = os.path.basename(words[0]) if words else ''
    if f.endswith(".py") or (not f.endswith('.sh') and interpreter in ('python', 'python3')):
        return [sys.executable, "-m", "py_compile", tmp]
    if interpreter in ('sh', 'dash'):
        return ['/bin/sh', '-n', tmp]
    if f.endswith(".sh") or interpreter == 'bash':
        return ["bash", "-n", tmp]
    # Evidence and documentation are UTF-8 data, never shell programs.
    return [sys.executable, "-c", "import pathlib,sys; s=pathlib.Path(sys.argv[1]).read_text(); assert chr(0) not in s", tmp]

def main(args):
    create = len(args) == 3 and args[0] == "--create"
    if len(args) != 3:
        sys.exit("usage: safe-edit.py <file> <old-file> <new-file> | --create <file> <source>")
    target = args[1] if create else args[0]
    # Resolve parent aliases, while rejecting a symlink target. The separate
    # lock inode survives replacement and is shared by creation and editing.
    f = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(target))), os.path.basename(target))
    lockpath = os.path.join(os.path.dirname(f), "." + os.path.basename(f) + ".safe-edit.lock")
    lockfd = os.open(lockpath, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lockfd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = None
        if create:
            data = open(args[2], "rb").read()
        else:
            original = os.lstat(f)
            if not stat.S_ISREG(original.st_mode):
                sys.exit("target must be a regular file; nothing changed")
            data = open(f, "rb").read()
            old, new = open(args[1], "rb").read(), open(args[2], "rb").read()
            if data.count(old) != 1:
                sys.exit(f"old text occurs {data.count(old)} times in {f}; nothing changed")
            replacement = data.replace(old, new, 1)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(f))
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data if create else replacement)
            try:
                r = subprocess.run(validation(f, tmp), capture_output=True, text=True)
            except (OSError, ValueError) as error:
                sys.exit('validation failed; live file untouched:\n' + str(error))
            if r.returncode:
                sys.exit("validation failed; live file untouched:\n" + r.stderr)
            if create:
                os.chmod(tmp, 0o644)
                os.link(tmp, f)  # exclusive creation, under the same target lock
                print("ok created", f)
            else:
                current = os.lstat(f)
                identity = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_mtime_ns, s.st_ctime_ns)
                if identity(current) != identity(original) or open(f, "rb").read() != data:
                    sys.exit("target changed during validation; live file untouched")
                os.chmod(tmp, original.st_mode)
                os.replace(tmp, f)
                print("ok", f)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


if __name__ == "__main__":
    main(sys.argv[1:])
