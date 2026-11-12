#!/usr/bin/env python3
# Owner 2026-11-11 DAILY-POLISH P1: the cloud review job embedded the full standing lessons (~140 KB) in every job. It now carries a
# digest: the preamble, then one complete line per lesson (continuations joined).
# Historical prefixes can omit later operative corrections. The CLI therefore
# publishes complete rules; digest() retains its bounded preview API for callers
# that need a display preview, which must never be enforced as review policy.
# A lesson starts at "^<n>. " with n greater than every earlier lesson number (a numbered list inside a lesson is a continuation).
# Usage: lessons-digest.py <standing-lessons.md> <digest.md>. The digest is rewritten only when its content changes.
import os, re, sys, tempfile

WIDTH = 220


def digest(text, width=WIDTH):
    pre, lessons, cur, top = [], [], None, 0
    for ln in text.splitlines():
        m = re.match(r"^(\d+)\.(?:\s+|$)(.*)$", ln)
        if m and int(m.group(1)) > top:
            top = int(m.group(1)); cur = [top, [m.group(2)]]; lessons.append(cur)
        elif cur is not None:
            cur[1].append(ln)
        elif ln.strip():
            pre.append(ln.strip())
    out = pre + [f"{n}. " + re.sub(r"\s+", " ", " ".join(x.strip() for x in parts)).strip()[:width] for n, parts in lessons]
    return "\n".join(out) + "\n"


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
