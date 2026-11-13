#!/usr/bin/env python3
"""Fail when a branch drops a REFERENCE to a test/check/validate script from a file while the referenced file still exists
(supervisor 2026-10-30, #1761: three test modules were removed from a VALIDATORS tuple that runs them against fixture trees;
removed-tests.py only sees test TITLES). A reference counts as kept when the same token is added back in the SAME file, or when a
changed delivery/evidence/*.md names the token (with the reason and the replacement coverage)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, re, subprocess, sys

base = sys.argv[1]
TOKEN = re.compile(r"[\w./-]*(?:test|check|validate)[\w.-]*\.(?:py|mjs|cjs|ts|tsx|js)\b")
EXCLUDE = (":!docs", ":!delivery", ":!contracts", ":!README.md", ":!.autopilot", ":!data", ":!drafts", ":!runbooks")
diff = subprocess.run(["git", "diff", "-U0", "--no-renames", base, "HEAD", "--", ".", *EXCLUDE],
                      capture_output=True, text=True, check=True).stdout
removed, added, path = {}, {}, None
for line in diff.splitlines():
    if line.startswith("+++ "):
        path = line[6:] if line.startswith("+++ b/") else None
        continue
    if line.startswith("--- ") or path is None:
        continue
    if line.startswith("-"):
        removed.setdefault(path, set()).update(t.split("/")[-1] for t in TOKEN.findall(line[1:]))
    elif line.startswith("+"):
        added.setdefault(path, set()).update(t.split("/")[-1] for t in TOKEN.findall(line[1:]))
changed = subprocess.run(["git", "diff", "--name-only", base, "HEAD", "--", "delivery/evidence"],
                         capture_output=True, text=True, check=True).stdout.split()
def removed_sections(text):
    """Only text under a heading that contains the word 'removed' counts as an explanation (a timing table that merely names a script does not)."""
    out, keep = [], False
    for ln in text.splitlines():
        if ln.startswith("#"):
            keep = "removed" in ln.lower()
        elif keep:
            out.append(ln)
    return "\n".join(out)
def _pr_body():
    """Baloot: justifications live in the PR body (AGENTS/BRIEF forbid evidence files in the repo)."""
    import os, subprocess as _sp
    if os.path.exists('.autopilot/pr-body.md'):
        return open('.autopilot/pr-body.md', encoding='utf-8', errors='ignore').read()
    r = _sp.run(['gh', 'pr', 'view', '--json', 'body', '-q', '.body'], capture_output=True, text=True, timeout=60)
    return r.stdout if r.returncode == 0 else ''
evidence = "\n".join(removed_sections(open(p, encoding="utf-8", errors="replace").read()) for p in changed if p.endswith(".md") and os.path.exists(p)) + "\n" + removed_sections(_pr_body())
tracked = set(subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n"))
by_name = {}
for t in tracked:
    by_name.setdefault(t.split("/")[-1], []).append(t)
bad = []
for f, toks in sorted(removed.items()):
    # a deleted or renamed-away file legitimately loses its references
    if f not in tracked:
        continue
    for t in sorted(toks - added.get(f, set())):
        if t in by_name and t not in evidence and not (f.endswith(".md")):
            bad.append(f"{f}: reference to {t} was removed but {by_name[t][0]} still exists")
if bad:
    print("A reference to a test/check/validate script was removed while the script still exists. For EACH one either:")
    print("  (a) restore the reference unchanged, or")
    print("  (b) name the script under a 'Removed or changed tests' heading of the PR BODY (Baloot: never an evidence file) with the reason it is no longer needed in that file and the")
    print("      exact replacement coverage (the same fixture/integration path must still run). Speed is not a valid reason by itself.")
    print("\n".join("  - " + b for b in bad))
    sys.exit(1)
print("removed-refs: OK")
