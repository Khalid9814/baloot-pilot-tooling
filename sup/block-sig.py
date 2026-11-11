#!/usr/bin/env python3
"""Signature of the blocking findings in a pre-review output (lesson 74). Prints a short hash of the normalized finding
headlines (numbered '**...**' findings and table rows marked STILL OPEN), or nothing if none were found."""
import hashlib, re, sys
t = open(sys.argv[1], errors="replace").read()
heads = re.findall(r"^\s*\d+\.\s+\*\*(.+?)\*\*", t, re.M)
heads += re.findall(r"^\|\s*(.+?)\s*\|\s*\*\*STILL OPEN", t, re.M)
norm = sorted({re.sub(r"[^a-z0-9]+", " ", re.sub(r"\[[^\]]*\]\([^)]*\)", "", h.lower())).strip() for h in heads})
norm = [n for n in norm if n]
if norm:
    print(hashlib.sha256("\n".join(norm).encode()).hexdigest()[:12])
