#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Lesson 240 (2026-11-11, #1717): a local-gate failure that reproduces identically on origin/main is a MAIN defect,
# not a PR defect. Rounds spent on it must not consume the PR's 5-round split budget, and splitting cannot fix it.
# Registry: baloot-state/main-known-failures.txt, one line per known main failure:
#   <fixed substring of the assertion line> | <fix packet TASK_CODE> | <main sha12 where reproduced by the supervisor>
# Exit 0 only when the evidence has >=1 failure assertion and EVERY one matches a registry substring; else exit 1.
# Fail closed: unreadable files, empty registry or no assertion lines -> exit 1 (the round counts as usual).
import re, sys
ev_path, reg_path = sys.argv[1], sys.argv[2]
try:
    ev = open(ev_path, encoding="utf-8", errors="replace").read().splitlines()
    reg = [l.split("|")[0].strip() for l in open(reg_path, encoding="utf-8")
           if l.strip() and not l.lstrip().startswith("#") and l.count("|") == 2]
except OSError:
    sys.exit(1)
# Owner 2026-11-11 DAILY-POLISH F2: also read the AUTO registry written after every main baseline (sup/main-known-auto.py: exact
# failing test names on clean origin/main), same format, beside the manual file. A missing auto file adds nothing.
import os
try:
    reg += [l.split("|")[0].strip() for l in open(os.path.join(os.path.dirname(os.path.abspath(reg_path)), "main-known-failures.auto.txt"), encoding="utf-8")
            if l.strip() and not l.lstrip().startswith("#") and l.count("|") == 2]
except OSError:
    pass
reg = [r for r in reg if len(r) >= 20]
if not reg:
    sys.exit(1)
if not re.search(r"^# Local CI gate summary: \d+ passed, [1-9]\d* failed", "\n".join(ev), re.M):
    sys.exit(1)
# The evidence truncates long failures ("... N lines omitted"), so judge the FULL gate log it names; missing log -> fail closed.
m = re.search(r"^Full log \(read only the section you need\): (\S+)", "\n".join(ev), re.M)
if not m:
    sys.exit(1)
try:
    ev = open(m.group(1), encoding="utf-8", errors="replace").read().splitlines()
except OSError:
    sys.exit(1)
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from failure_census import census,terminal_rows
try:
    rows=terminal_rows(m.group(1));fails=census(rows)
except (OSError,ValueError,KeyError,TypeError):sys.exit(1)
sys.exit(0 if fails and all(any(r in line or r=='ASSERTION_SHA256: '+__import__('hashlib').sha256(line.encode()).hexdigest() for r in reg) for line in fails) else 1)
