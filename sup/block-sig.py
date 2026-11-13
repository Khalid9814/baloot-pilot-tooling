#!/usr/bin/env python3
"""Signature of the blocking findings in a pre-review output (lesson 74). Prints a short hash of the normalized finding
headlines (numbered '**...**' findings and table rows marked STILL OPEN), or nothing if none were found."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib, re, sys
t = open(sys.argv[1], errors="replace").read()
heads = re.findall(r"^\s*\d+\.\s+\*\*(.+?)\*\*", t, re.M)
heads += re.findall(r"^\|\s*(.+?)\s*\|\s*\*\*STILL OPEN", t, re.M)
norm = sorted({re.sub(r"[^a-z0-9]+", " ", re.sub(r"\[[^\]]*\]\([^)]*\)", "", h.lower())).strip() for h in heads})
norm = [n for n in norm if n]
if norm:
    print(hashlib.sha256("\n".join(norm).encode()).hexdigest()[:12])
