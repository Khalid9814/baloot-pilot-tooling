#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# Owner 2026-11-11 DAILY-POLISH F3: a packet whose EXPECTED_FILES touch a verifier (scripts/verify-*, scripts/move-identity/*, or any
# path containing "verifier") is released / accepted only when its REQUIRED PROPERTIES state BOTH
#   (1) a closed-world classification: an explicit allowlist (closed set) AND that everything else fails closed, and
#   (2) a generated or exhaustive negative test.
# Used by sup/queue-gate.sh (keeps the packet queued) and sup/accept-packet.sh (refuses the override).
# Exit 0 = allowed (not a verifier slice, or both properties stated); 1 = refused (reason on stdout); 2 = unreadable (callers refuse).
import re, sys

EXEMPT_LINE = "VERIFIER-SCOPE: refactor-only (behaviour-preserving; no classification or acceptance logic added or changed)"
KEY = re.compile(r"^[A-Z][A-Z0-9_ ()/-]*:")
PATH = re.compile(r"[A-Za-z0-9_.*-]+(?:/[A-Za-z0-9_.*-]*)+")
ALLOWLIST = re.compile(r"\b(allow-?list|closed[- ](?:world|set|list)|whitelist)\b", re.I)
FAILS_CLOSED = re.compile(r"\b(fail(?:s|ed|ing)?[- ]closed|everything else|anything else|all else|any other\b[^.;]*\b(?:fail|reject|refus)\w*)", re.I)
GEN_NEG = re.compile(r"\b(generated|exhaustive(?:ly)?|enumerat\w+|property-based|fuzz\w*)\b[^.;]{0,120}\b(negative|bypass|mutation|reject\w*)"
                     r"|\b(negative|bypass|mutation)\b[^.;]{0,120}\b(generated|exhaustive(?:ly)?|enumerat\w+|property-based|fuzz\w*)", re.I)


def section(lines, names):
    out, on = [], False
    for ln in lines:
        if KEY.match(ln):
            k = ln.split(":", 1)[0].strip().upper().replace("_", " ")
            if on and k not in names:
                break
            if k in names:
                on = True
                out.append(ln.split(":", 1)[1])
                continue
        elif on:
            out.append(ln)
    return "\n".join(out)


def verifier_paths(expected):
    return sorted({p for p in PATH.findall(expected)
                   if p.startswith("scripts/verify-") or p.startswith("scripts/move-identity/") or p == "scripts/move-identity" or "verifier" in p.lower()})


def judge(text):
    lines = text.splitlines()
    vp = verifier_paths(section(lines, {"EXPECTED FILES"}))
    if not vp:
        return 0, "not a verifier slice"
    # Coordinator 2026-11-11 (F3 was too broad: pure moves/splits and verifier test-file edits were held): a packet that declares the
    # EXACT line below is exempt; the cloud reviewer blocks any behaviour change. The exemption is reported (callers log it).
    if any(ln.strip() == EXEMPT_LINE for ln in lines):
        return 0, f"EXEMPT verifier slice ({', '.join(vp[:4])}{' ...' if len(vp) > 4 else ''}): VERIFIER-SCOPE refactor-only declared"
    props = section(lines, {"REQUIRED PROPERTIES"})
    missing = []
    if not (ALLOWLIST.search(props) and FAILS_CLOSED.search(props)):
        missing.append("a closed-world classification (explicit allowlist; everything else fails closed)")
    if not GEN_NEG.search(props):
        missing.append("a generated or exhaustive negative test")
    if missing:
        return 1, (f"verifier slice ({', '.join(vp[:4])}{' ...' if len(vp) > 4 else ''}) whose REQUIRED PROPERTIES do not state "
                   + " and ".join(missing) + " (owner DAILY-POLISH F3)")
    return 0, "verifier slice with closed-world classification and generated/exhaustive negative test"


if __name__ == "__main__":
    try:
        txt = open(sys.argv[1], encoding="utf-8").read()
    except (OSError, IndexError) as e:
        print(f"packet unreadable: {e}")
        sys.exit(2)
    rc, why = judge(txt)
    print(why)
    sys.exit(rc)
