#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# ROOTFIX6-A NO_TASK: repo Standing Lesson 23 requires every new test to have a CI consumer. The CI consumer is the owner-approved
# stab-001a hunk (install bubblewrap + sysctl + bwrap verify + node --test of the fixture test), so it moves from B to A.
import os, glob
S = "/home/khalid/work/baloot-autopilot3/baloot-state"; Q = S + "/priority-queue"
for f in glob.glob(Q + "/00-requeued-*.md"):
    if "ROOTFIX6-A" in open(f).read():
        os.remove(f); print("removed", f)
b = open(Q + "/03-1665-B.md").read()
start = b.index("ISSUE_NUMBER:"); end = b.index("README_IMPACT:")
COMMON = b[start:end]
A = f"""# PRIORITY TASK — Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)
TASK_CODE: ROOTFIX6-A
TASK_TITLE: Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)
WORK_BRANCH: codex/impl-rootfix6-a
EXPECTED_FILES: scripts/ci-postgres-fixture-isolation.sh (NEW), scripts/ci-postgres-fixture-isolation.test.mjs (NEW),
  .github/workflows/stab-001a-qualification-ci.yml (ONLY the owner-approved #1665 step = the CI consumer of the new test required by
  Standing Lesson 23: `Install and verify fixture sandbox prerequisites, then test` — apt-get install bubblewrap, the line
  `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, verify `bwrap --version` = bubblewrap 0.9.0, bwrap smoke run,
  `node --test scripts/ci-postgres-fixture-isolation.test.mjs`; byte-identical to #1665's approved hunk, sha256 84dbd93b…),
  plus any existing test that pins the stab-001a workflow's steps (git grep stab-001a-qualification-ci -- scripts apps), for that step only;
  scripts/ci-parity-report-gates.workflow-coverage.mjs only if it must list the step, and it must stay <= 600 lines.
  NOT here (slice B): routing the qualification entry point through the script, ci-execution-plan, ci-parity.sh, README.
Each file at most 600 lines.
CORRECTION (supervisor, 2026-11-09 22:15Z): the first packet for this slice omitted the CI consumer and ended SCOPE_UPDATE_REQUIRED.
  This packet is the agreed scope adjustment within the owner-approved #1665 split objective.
"""
A += COMMON + """README_IMPACT: NONE. README_IMPACT_REASON: the script is only exercised by its own CI test step; README changes ship with the wiring in slice B.
COMMIT MESSAGE: ci: add isolated disposable postgresql fixture script and its ci test step (ROOTFIX6-A)
PR: draft; title "ci(ROOTFIX6-A): Isolated disposable PostgreSQL cluster script, tests and their CI consumer (slice A of #1665)".
NEXT_TASK: ROOTFIX6-B.
"""
open(Q + "/02-1665-A.md.tmp", "w").write(A); os.replace(Q + "/02-1665-A.md.tmp", Q + "/02-1665-A.md")
# B: the stab-001a step now ships in A; B only routes the qualification entry point through the script.
b = b.replace("EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (ONLY the owner-approved step: install bubblewrap, the line\n"
              "  `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, verify bwrap 0.9.0, bwrap smoke run, node --test of the fixture test — byte-identical\n"
              "  to #1665's approved hunk),",
              "EXPECTED_FILES: .github/workflows/stab-001a-qualification-ci.yml (ONLY to route the qualification entry point through the script; the\n"
              "  bubblewrap/sysctl test step already shipped in ROOTFIX6-A),")
assert "already shipped in ROOTFIX6-A" in b
open(Q + "/03-1665-B.md.tmp", "w").write(b); os.replace(Q + "/03-1665-B.md.tmp", Q + "/03-1665-B.md")
# pre-approval table: A now changes stab-001a too (same owner-approved hunk)
t = S + "/owner-preapproved-github.tsv"; tt = open(t).read()
if "\nROOTFIX6-A\t" not in tt:
    tt += "ROOTFIX6-A\t.github/workflows/stab-001a-qualification-ci.yml\thttps://github.com/Khalid9814/baloot-platform/pull/1665#issuecomment-6752436931\n"
    open(t + ".tmp", "w").write(tt); os.replace(t + ".tmp", t)
print("ok")
