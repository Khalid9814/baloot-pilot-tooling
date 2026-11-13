#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
# #1692 hit the owner's 5-round limit (lesson 132). The defect class is design, not size: each round closed one bypass of a
# syntactic hook detector and review found the next. The slice that replaces it uses a STRICT whole-scaffolding rule that fails closed.
import os, subprocess, hashlib, glob
D = "/home/khalid/work/baloot-autopilot3"; S = D + "/baloot-state"; R = D + "/baloot-runs/main-baseline/repo"; Q = S + "/priority-queue"
os.makedirs(S + "/split-1692", exist_ok=True)
diff = subprocess.run(["git", "-C", R, "diff", "origin/main...pr1692"], capture_output=True, check=True).stdout
SRC = S + "/split-1692/pr1692-full-baab7889.diff"; open(SRC, "wb").write(diff); SHA = hashlib.sha256(diff).hexdigest()
def w(p, t):
    open(p + ".tmp", "w").write(t); os.replace(p + ".tmp", p)
w(S + "/split-1692.md", f"""# #1692 split (owner rule «الحد من الان 5 جولات ثم تقسيم», lesson 132; split-checkpoint 2026-11-09T23:11Z)
Reason: 5 fix rounds; every round closed one way a hook could change scope unseen (alias, global describe, helper, now a hook inside another
test's arguments) and review found the next: a denylist that cannot close. Cut by DESIGN, not by size:
  A MOVE-ID-SPLIT-1A: strict test-level split verifier — everything except the moved test calls must be identical; test-call arguments must be
    literal (string title + function literal); anything else = logic change (fail closed). No pattern lists.
  Later relaxations (if any are ever needed) only as separate owner-selected tasks.
Dependent queue items (SPLIT-VERIFY-PV2-1, SERVER-SPLIT-PRISMA-1) now gate on MOVE-ID-SPLIT-1A.
Source: {SRC} (sha256 {SHA}). #1692 closed as superseded (branch kept).
""")
w(Q + "/02-move-id-split-1a.md", f"""# PRIORITY TASK — Strict test-level split verifier for verify-move-identity (replaces #1692)
TASK_CODE: MOVE-ID-SPLIT-1A
TASK_TITLE: Strict test-level split verifier for verify-move-identity (replaces #1692)
ISSUE_NUMBER: 1527
Decision: owner option 1 for #1681 («أداة تحقق ثانية...», a test-level identity verifier) + owner limit «الحد من الان 5 جولات ثم تقسيم» (lesson 132); split-1692.md.
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-move-id-split-1a
SOURCE MATERIAL (read-only; reuse what is sound, do not copy the denylist parts): {SRC} (sha256 {SHA})
  plus EVERY review finding of #1692 (gh pr view 1692 --comments; baloot-state/guidance-used-1692-*; baloot-state/evidence-1692.md). The bypasses found:
  aliased hook import; global/unbound describe; hook registered by a helper; hook inside another test call's eagerly evaluated arguments.
REQUIRED PROPERTY (fail closed by construction, no pattern lists):
  A test-level split (one spec file -> the same file + new spec files) reports logic 0 ONLY IF all of these hold, compared on normalized AST text
  with the TypeScript compiler API already used by scripts/move-identity:
  1. every moved test call has exactly the form <testFn>(<string literal>, <function literal>[, <numeric literal timeout>]) — any other argument
     form (calls, sequences, identifiers, spreads, templates with substitutions) is a logic change;
  2. the source file with ALL such test calls removed is identical before and after the split (same statement order);
  3. each destination file with its moved test calls removed is identical to the ORIGINAL source file with all test calls removed
     (same imports, hooks, describe nesting, helpers, top-level statements, order) — the moved tests keep exactly the scope they had;
  4. each moved test sits in the destination at the same describe path (same chain of describe titles) as in the source;
  5. the set of test calls is preserved exactly (each original test appears once, in the source or one destination, byte-identical after normalization);
  6. anything the verifier cannot classify with certainty -> logic change.
TESTS (in the existing test file scripts/move-identity/test-level-split.test.mjs or the PR's equivalent): one regression per #1692 bypass (4) that must report
  logic > 0, plus: a hook added only in a destination; a describe title changed; a test duplicated; a positive control (pure split) = logic 0.
EXPECTED_FILES: scripts/move-identity/classify.mjs, scripts/move-identity/registrations.mjs, scripts/move-identity/test-level-splits.mjs (NEW),
  scripts/move-identity/test-level-split.test.mjs (NEW), scripts/verify-move-identity-review.test.mjs; each file <= 600 lines.
  CI consumer: the new test must be run by the existing command that runs scripts/move-identity tests (find it with git grep; if that requires a
  .github or ci-parity change, include exactly that line and say so in the PR).
LIBRARY-FIRST: typescript compiler API (ts.createSourceFile, ts.forEachChild, ts.isStringLiteral, ts.isArrowFunction/isFunctionExpression); record
  LIBRARY_ADMISSION per rules/library-docs.md before the first edit.
SAFETY_CHECK: only EXPECTED_FILES; no test deleted or weakened; every existing move-identity test still passes; fail closed.
VERIFICATION: node --test scripts/move-identity/*.test.mjs scripts/verify-move-identity-review.test.mjs; npm run lint; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: internal verifier behaviour.
MERGE POLICY: standing authorization via the merge gate. Risk HIGH (verifier that can falsely authorize a change): full review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: refactor(move-identity): strict test-level split verification (MOVE-ID-SPLIT-1A)
PR: draft; title "refactor(MOVE-ID-SPLIT-1A): strict test-level split verification" (the "(MOVE-ID-SPLIT-1A)" is required: dependent items gate on it).
""")
for f in glob.glob(Q + "/*.md"):
    t = open(f).read()
    if "GATE-TASK-MERGED:" in t and "MOVE-ID-SPLIT-1" in t:
        t2 = t.replace("MOVE-ID-SPLIT-1 ", "MOVE-ID-SPLIT-1A ").replace("MOVE-ID-SPLIT-1\n", "MOVE-ID-SPLIT-1A\n")
        if t2 != t: w(f, t2); print("regated", os.path.basename(f))
os.replace(S + "/ESCALATE-1692", S + "/ESCALATE-1692.handled-split-2330")
print(SHA)
