#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-11 DAILY-POLISH P2: merge-time overlap exemption for DISJOINT hunks (mergegate.sh overlap step only; the queue gate is
# unchanged). Input on stdin: the overlapcheck.py output that reported CONFLICT for the PR checked out in <repo> at <self ref>.
# Exempt (exit 0, prints "overlap exempt: disjoint hunks ...") only when EVERY CONFLICT line is "<path>  <-  open PR #<n> (...)" and,
# for every such (path, n): both PRs change <path> as a plain text modification, the file is byte-identical at both merge bases with
# origin/main, and no hunk of one (git diff origin/main...<pr> -U0, old-side line ranges) overlaps or comes within 3 lines of a hunk of
# the other. Anything else - a packet/claim conflict, an added/deleted/renamed/binary file, an unreadable ref - holds (exit 1).
# Usage: overlap-hunks.py <repo> <self ref>   (fetches pull/<n>/head into refs/remotes/pr/<n>, as sup/approve-github.sh does)
import re, subprocess, sys

GAP = 3
OPEN_PR = re.compile(r"^CONFLICT (\S.*?)  <-  open PR #(\d+) \(")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@")


def git(repo, *a):
    r = subprocess.run(["git", "-C", repo, *a], capture_output=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(a[:3])} failed: {r.stderr.decode(errors='replace').strip()[:160]}")
    return r.stdout


def ranges(diff_bytes):
    """Old-side line ranges [start, end] of every hunk; a pure insertion after line a (count 0) is the point [a, a]."""
    out = []
    for ln in diff_bytes.decode("utf-8", errors="replace").splitlines():
        m = HUNK.match(ln)
        if m:
            a, b = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            out.append((a, a + b - 1) if b > 0 else (a, a))
    return out


def near(r1, r2, gap=GAP):
    return any(s1 <= e2 + gap and s2 <= e1 + gap for s1, e1 in r1 for s2, e2 in r2)


def plain_modification(repo, base, ref, path):
    st = git(repo, "diff", "--no-renames", "--name-status", f"{base}...{ref}", "--", path).decode().split()
    num = git(repo, "diff", "--no-renames", "--numstat", f"{base}...{ref}", "--", path).decode().split()
    return st[:1] == ["M"] and num[:1] != ["-"]


def judge(repo, self_ref, report, base="origin/main", fetch=True):
    lines = [l for l in report.splitlines() if l.startswith("CONFLICT")]
    if not lines:
        return False, "no CONFLICT lines to adjudicate"
    pairs = []
    for l in lines:
        m = OPEN_PR.match(l)
        if not m:
            return False, f"non-PR conflict holds: {l[:120]}"
        pairs.append((m.group(1).strip(), m.group(2)))
    detail = []
    for path, n in pairs:
        other = f"refs/remotes/pr/{n}"
        if fetch:
            git(repo, "fetch", "-q", "origin", f"+pull/{n}/head:{other}")
        mb_self = git(repo, "merge-base", base, self_ref).decode().strip()
        mb_other = git(repo, "merge-base", base, other).decode().strip()
        try:
            same = git(repo, "rev-parse", f"{mb_self}:{path}") == git(repo, "rev-parse", f"{mb_other}:{path}")
        except RuntimeError:
            return False, f"{path}: not present at a merge base (new file) - hold"
        if not same:
            return False, f"{path}: differs between the two merge bases - hold"
        if not (plain_modification(repo, base, self_ref, path) and plain_modification(repo, base, other, path)):
            return False, f"{path}: not a plain text modification in both PRs - hold"
        r1 = ranges(git(repo, "diff", "--no-renames", "-U0", f"{base}...{self_ref}", "--", path))
        r2 = ranges(git(repo, "diff", "--no-renames", "-U0", f"{base}...{other}", "--", path))
        if not r1 or not r2 or near(r1, r2):
            return False, f"{path}: hunks overlap or are within {GAP} lines of #{n}'s - hold"
        detail.append(f"{path} vs #{n} ({len(r1)}/{len(r2)} hunks)")
    return True, "overlap exempt: disjoint hunks: " + "; ".join(detail)


if __name__ == "__main__":
    try:
        ok, why = judge(sys.argv[1], sys.argv[2], sys.stdin.read())
    except Exception as e:  # noqa: BLE001 - fail closed: hold
        ok, why = False, f"overlap hunk check error ({type(e).__name__}: {str(e)[:160]}) - hold"
    print(why)
    sys.exit(0 if ok else 1)
