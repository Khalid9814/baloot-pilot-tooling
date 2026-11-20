#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-11 DAILY-POLISH F2: after every main baseline (sup/main-baseline.sh) write the EXACT names of the tests that failed on
# clean origin/main to baloot-state/main-known-failures.auto.txt, in sup/main-known-only.py's registry format:
#   <exact test name> | MAIN-BASELINE | <main sha12>
# Sources: node --test TAP "not ok N - <name>", node spec reporter "✖ <name> (<duration>)", Vitest "FAIL <file> > ... > <name>" and
# "× <name>" rows. Exact names only: nothing is shortened, generalised or pattern-matched; gate-tool rows ("FAIL commit-trailers: ...",
# "FAIL <n>s <command>") are not test names and are skipped. The file is REPLACED each baseline (a fixed test leaves the registry).
# Usage: main-known-auto.py <main sha> <out file> <gate log file>...
import hashlib,os, re, sys, tempfile

TAP = re.compile(r"^\s*not ok \d+ - (.+?)(?:\s+#\s.*)?\s*$")
SPEC = re.compile(r"^\s*✖ (.+?) \(\d+(?:\.\d+)?m?s\)\s*$")
VITEST_FAIL = re.compile(r"^\s*FAIL\s+(\S.*? > .+?)\s*(?:\[.*\])?\s*$")
VITEST_X = re.compile(r"^\s*[×✗] (.+?)(?:\s+\d+(?:\.\d+)?m?s)?\s*$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


def names(lines):
    out = []
    for raw in lines:
        ln = ANSI.sub("", raw.rstrip("\n"))
        for rx in (TAP, SPEC, VITEST_FAIL, VITEST_X):
            m = rx.match(ln)
            if m:
                n = m.group(1).strip()
                if n and "|" not in n and n != "failing tests:":
                    out.append(n)
                break
    return sorted(set(out))


def main(argv):
    if len(argv) < 3 or not re.fullmatch(r"[0-9a-f]{12,40}", argv[0]):
        print("usage: main-known-auto.py <main sha> <out> <log>...", file=sys.stderr)
        return 2
    sha12, out, logs = argv[0][:12], argv[1], argv[2:]
    found = []
    unavailable = False
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from failure_census import census,terminal_rows
    for p in logs:
        rows=terminal_rows(p)
        if rows is None and (os.path.lexists(p + ".commands.jsonl") or
                             os.path.lexists(p + ".commands.seal.json")):
            print(f"invalid or unavailable failure census: {p}", file=sys.stderr)
            unavailable = True
        complete=census(rows) if rows else None
        if complete:found+=complete
    found = sorted(set(found))
    body = ("# AUTO registry (DAILY-POLISH F2): exact test names failing on clean origin/main, written by sup/main-known-auto.py after each\n"
            f"# main baseline. Replaced every run; edit main-known-failures.txt (manual) instead. main {sha12}\n"
            + "".join(f"# assertion {n}\nASSERTION_SHA256: {hashlib.sha256(n.encode()).hexdigest()} | MAIN-BASELINE | {sha12}\n" for n in found))
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(out)))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(tmp, 0o644)
    os.replace(tmp, out)
    print(f"{len(found)} failing test name(s) on main {sha12} -> {out}")
    return 1 if unavailable else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
