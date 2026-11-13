#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# #1697 (MOVE-ID-SPLIT-1A) hit the owner's 5-round limit. Same class as #1692: every allowlist entry ("beforeEach is per-test", "describe callback")
# was bypassed by a look-alike (a local function named beforeEach, a default parameter initializer). Cut by design again, but to the MINIMAL
# allowlist that needs no name semantics: duplicated scaffolding may only be binding imports and type-only declarations, plus describe wrappers
# whose callee is proven to be the vitest import and whose callback has no parameters. Everything else = logic change (fail closed).
import os, subprocess, hashlib, glob
D = "/home/khalid/work/baloot-autopilot3"; S = D + "/baloot-state"; repo = "/home/khalid/work/baloot-platform"; Q = S + "/priority-queue"
subprocess.run(["git", "-C", repo, "fetch", "-q", "origin", "main", "pull/1697/head:refs/remotes/pr/1697"], check=True)
diff = subprocess.run(["git", "-C", repo, "diff", "origin/main...pr/1697"], capture_output=True, check=True).stdout
os.makedirs(S + "/split-1697", exist_ok=True)
SRC = S + "/split-1697/pr1697-full-15cdf64b.diff"; open(SRC, "wb").write(diff); SHA = hashlib.sha256(diff).hexdigest()
def w(p, t): open(p + ".tmp", "w").write(t); os.replace(p + ".tmp", p)
w(S + "/split-1697.md", f"""# #1697 split (owner rule, lesson 132; checkpoint 2026-11-10 08:30Z)
Second verifier PR in this class (#1692, #1697): each allowlist entry was bypassed by a look-alike (local function named beforeEach; default
parameter initializers on a describe callback). Replacement MOVE-ID-SPLIT-1B uses the minimal allowlist that needs no name semantics.
Splits whose shared scaffolding has hooks or setup code will NOT verify automatically: they fail closed (logic > 0) by design.
Source: {SRC} (sha256 {SHA}). Dependents re-gated to MOVE-ID-SPLIT-1B. #1697 closed as superseded (branch kept).
""")
pk = f"""# PRIORITY TASK — Minimal fail-closed test-level split verifier for verify-move-identity (replaces #1692 and #1697)
TASK_CODE: MOVE-ID-SPLIT-1B
TASK_TITLE: Minimal fail-closed test-level split verifier for verify-move-identity
ISSUE_NUMBER: 1527
Decision: owner option 1 for #1681 (a test-level identity verifier) + owner limit «الحد من الان 5 جولات ثم تقسيم» (lesson 132); split-1692.md, split-1697.md.
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-move-id-split-1b
SOURCE MATERIAL (reuse what is sound): {SRC} (sha256 {SHA}) and every finding on #1692 and #1697 (gh pr view 1692/1697 --comments; baloot-state/evidence-1697.md,
  guidance-used-1692-*, guidance-used-1697-*). Bypasses found so far: aliased hooks, global describe, helper-registered hooks, hooks inside another test's
  arguments, relative imports resolving elsewhere, once-per-file hooks duplicated, a local function named beforeEach, default parameter initializers.
REQUIRED PROPERTY (fail closed, minimal allowlist, no name semantics):
  1. destination files live in the same directory as the source (keep); relativeDependenciesMatch still runs (keep);
  2. moved test calls: <testFn>(<string literal>, <function literal with NO parameters>[, <numeric literal>]); testFn must be a binding imported from 'vitest'
     (resolve the symbol with the TypeScript checker or by proving the identifier is an ImportSpecifier from 'vitest' with no shadowing declaration in scope);
  3. scaffolding that is DUPLICATED into a destination may contain ONLY: import declarations that bind names (no side-effect-only imports), type-only
     declarations (type/interface, `import type`), and describe(...) calls whose callee is the 'vitest' import binding (proven as in 2), whose title is a
     string literal and whose callback has ZERO parameters; nothing else — no hooks of any kind, no function/class/variable declarations, no expressions;
  4. any other duplicated statement, or anything unclassifiable -> logic change (fail closed). Splits needing hooks are reviewed manually (by design).
TESTS: one regression per bypass listed above (each must report logic > 0) + a positive control (imports + describe + literal tests) reporting logic 0.
  Put them in scripts/move-identity/test-level-split.test.mjs (NEW) imported from scripts/verify-move-identity-review.test.mjs (CI consumer).
EXPECTED_FILES: scripts/move-identity/classify.mjs (net-zero: 599 lines), scripts/move-identity/registrations.mjs, scripts/move-identity/test-level-splits.mjs (NEW),
  scripts/move-identity/test-level-split.test.mjs (NEW), scripts/verify-move-identity-review.test.mjs; new files <= 600 lines.
LIBRARY-FIRST: typescript compiler API (createSourceFile/forEachChild/TypeChecker or ImportSpecifier analysis); LIBRARY_ADMISSION per rules/library-docs.md.
LOCAL GATE: owner exception for CI-cost work (2026-11-08): light gate locally, heavy checks on GitHub CI.
SAFETY_CHECK: only EXPECTED_FILES; no existing move-identity test deleted or weakened; fail closed.
VERIFICATION: node --test scripts/move-identity/*.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: internal verifier behaviour.
MERGE POLICY: standing authorization via the merge gate. Risk HIGH (verifier that can falsely authorize a change): full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: refactor(move-identity): minimal fail-closed test-level split verification (MOVE-ID-SPLIT-1B)
PR: draft; title "refactor(MOVE-ID-SPLIT-1B): minimal fail-closed test-level split verification".
"""
w(S + "/dryrun/02-move-id-split-1b.md", pk)
for f in glob.glob(Q + "/*.md") + glob.glob(S + "/dedicated-queue/*.md"):
    t = open(f).read(); t2 = t.replace("MOVE-ID-SPLIT-1A", "MOVE-ID-SPLIT-1B")
    t2 = "\n".join(l for l in t2.split("\n") if not (l.startswith("GATE-MERGED:") and l.split(":",1)[1].split() == ["1697"]))
    if t2 != t: w(f, t2); print("regated", os.path.basename(f))
os.replace(S + "/ESCALATE-1697", S + "/ESCALATE-1697.handled-split-0840")
print(SHA)
