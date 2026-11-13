#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-11 DAILY-POLISH P1: the cloud review job embedded the full standing lessons (~140 KB) in every job. It now carries a
# digest: the preamble, then one complete line per lesson (continuations joined).
# Historical prefixes can omit later operative corrections. The CLI therefore
# publishes complete rules; digest() retains its bounded preview API for callers
# that need a display preview, which must never be enforced as review policy.
# A lesson starts at "^<n>. " with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).
# Usage: lessons-digest.py <standing-lessons.md> <digest.md>. The digest is rewritten only when its content changes.
import os, re, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))

WIDTH = 220


def digest(text, width=WIDTH):
    from lesson_inventory import inventory
    lessons=inventory(text)
    pre=text[:re.search(r'^\d+\.',text,re.M).start()].strip()
    out=([pre] if pre else [])+[f"{n}. "+re.sub(r'\s+',' ',body)[:width] for n,body in lessons]
    return "\n".join(out)+"\n"


def main(src, dst):
    with open(src, encoding="utf-8") as source:
        new = digest(source.read(), width=None)
    try:
        with open(dst, encoding="utf-8") as current:
            if current.read() == new:
                return 0
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(dst)))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(new)
    os.chmod(tmp, 0o644)
    os.replace(tmp, dst)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
