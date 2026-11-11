#!/usr/bin/env python3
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
fails = [l for l in ev if re.search(r"(AssertionError|Error:|✖ |FAIL\b(?!\s+\d+s\s))", l) and "GATE EXIT CODE" not in l]
# Ignore the generic 'FAIL <n>s <command>' summary rows (matched out above) and test-runner stack lines.
fails = [l for l in fails if not l.strip().startswith(("at ", "## FAIL:"))]
if not fails:
    sys.exit(1)
sys.exit(0 if all(any(r in l for r in reg) for l in fails) else 1)
