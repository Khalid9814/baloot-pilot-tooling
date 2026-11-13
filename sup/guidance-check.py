#!/usr/bin/env python3
"""Check a supervisor guidance draft BEFORE it is published to baloot-state/guidance-<pr>.md (lessons 68/69, owner 2026-11-09:
«هذا لازم مايتكرر»). Three of my guidance mistakes cycled PRs for hours; each one is now a mechanical check:

  G1 (lesson 69) evidence vs gate mode: a PR with a github-ci-only-<pr> marker runs heavy checks on GitHub CI only. Guidance
     must not require a heavy LOCAL command (gate.py, test:verifier-targets, heavy.sh, full real-postgres suites) as evidence.
  G2 (lesson 68 addendum) "no change" guidance must carry an expiry: it has to say it ends when a new review finding appears.
  G3 (lesson 68) a guidance that asserts a repository contract ("required by", "must update", "contract") must cite file:line.
  G4 scope: any "add to EXPECTED_FILES" must name exact paths (no globs/dirs) and must not include .github/ unless the PR has an
     owner-approved-github-<pr> marker.

Usage: guidance-check.py <pr> <draft-file>     exit 0 = publish allowed, 1 = blocked (reasons printed)
"""
from __future__ import annotations
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)

import re
import sys
from pathlib import Path

STATE = Path("/home/khalid/work/baloot-autopilot3/baloot-state")
HEAVY = re.compile(r"(gate\.py|test:verifier-targets|heavy\.sh|real-postgres|npm run test:ci-parity-postgres|full (local )?gate)", re.I)
REQUIRE = re.compile(r"\b(run|record|requires?|must|exact command|evidence)\b", re.I)
NO_CHANGE = re.compile(r"(no (file|code) change|do not edit|make no file change|don't edit)", re.I)
EXPIRY = re.compile(r"(expires?|ends?|no longer applies|until a new (review )?finding|new finding)", re.I)
CONTRACT = re.compile(r"(required by|repository contract|must update|contract requires)", re.I)
# Coordinates cite source locations; their validity must not depend on a
# JavaScript-only extension list (mobile findings routinely cite Dart).
CITE = re.compile(r"[\w./-]+\.(?:mjs|cjs|js|jsx|ts|tsx|dart|json|md|yaml|yml|sh|py|sql|css|html|toml):[1-9][0-9]*\b")
EXPECTED = re.compile(r"(add(ed)? to (this PR's )?EXPECTED_FILES|EXPECTED_FILES now includes)", re.I)


def check(pr: str, text: str, state: Path = STATE) -> list[str]:
    errs: list[str] = []
    ci_only = (state / f"github-ci-only-{pr}").exists()
    gh_ok = (state / f"owner-approved-github-{pr}").exists()
    lines = text.splitlines()
    if ci_only:
        for i, ln in enumerate(lines, 1):
            if HEAVY.search(ln) and REQUIRE.search(ln) and not re.search(r"(GitHub CI|do not run|not run gate|don't run|never run)", ln, re.I):
                errs.append(f"G1 line {i}: PR #{pr} is github-ci-only; do not require a heavy LOCAL command as evidence: {ln.strip()[:120]}")
    if NO_CHANGE.search(text) and not EXPIRY.search(text):
        errs.append("G2: 'no change' guidance has no expiry (say it ends when a new review finding appears)")
    for i, ln in enumerate(lines, 1):
        if CONTRACT.search(ln) and not CITE.search(ln) and not re.search(r"(not required|no repository contract|no contract)", ln, re.I):
            errs.append(f"G3 line {i}: contract claim without file:line citation: {ln.strip()[:120]}")
    if EXPECTED.search(text):
        for i, ln in enumerate(lines, 1):
            if re.search(r"^\s*[-*]\s+`?\.github/", ln) and not gh_ok:
                errs.append(f"G4 line {i}: .github path added to scope without owner-approved-github-{pr}")
            if re.search(r"^\s*[-*]\s+`?[\w./-]*(\*|/)`?\s*$", ln):
                errs.append(f"G4 line {i}: scope entry is a glob or directory, name exact files: {ln.strip()[:120]}")
    return errs


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    pr, draft = argv
    errs = check(pr, Path(draft).read_text())
    for e in errs:
        print("BLOCKED", e)
    if not errs:
        print(f"OK guidance for #{pr} passes G1-G4")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
