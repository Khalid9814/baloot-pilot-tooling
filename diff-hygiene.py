#!/usr/bin/env python3
"""Fail when a branch adds mechanical-rewrite artifacts to TS/JS sources (supervisor 2026-10-30, #1765):
a multi-line import collapsed into one line longer than 160 chars, and runs of 2+ added blank lines.
A new single-line import is not flagged (only a file whose diff also removes a multi-line import header)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, subprocess, sys

base = sys.argv[1]
diff = subprocess.run(["git", "diff", "-U0", base, "HEAD", "--", "*.ts", "*.tsx", "*.js", "*.mjs", "*.cjs"],
                      capture_output=True, text=True, check=True).stdout
bad, files = [], {}
path, blank_run = None, 0
for line in diff.splitlines():
    if line.startswith("+++ "):
        path, blank_run = line[6:], 0
        files.setdefault(path, {"long": [], "removed_multiline": False})
        continue
    if line.startswith("--- "):
        continue
    if line.startswith("@@"):
        blank_run = 0
        continue
    if line.startswith("-"):
        if re.match(r"\s*import\b.*\{\s*$", line[1:]):
            files[path]["removed_multiline"] = True
        continue
    if line.startswith("+"):
        body = line[1:]
        if re.match(r"\s*import\s", body) and len(body) > 160:
            files[path]["long"].append(len(body))
        if body.strip() == "":
            blank_run += 1
            if blank_run == 2:
                bad.append(f"{path}: 2+ consecutive blank lines added (leftover from removed code)")
        else:
            blank_run = 0
    else:
        blank_run = 0
for p, info in files.items():
    if info["removed_multiline"]:
        for n in info["long"]:
            bad.append(f"{p}: multi-line import collapsed into one {n}-char line (keep the multi-line layout)")
if bad:
    print("diff-hygiene: mechanical rewrite artifacts found:")
    print("\n".join(sorted(set(bad))))
    sys.exit(1)
print("diff-hygiene: OK")
