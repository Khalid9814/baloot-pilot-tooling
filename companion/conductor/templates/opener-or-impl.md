MODEL: $model
Read BRIEF.md first.
TASK $task — implement the narrow $item slice: $title.
TASK_CODE: $item
PLAN_SOURCE: $sources
MACHINE: $machine   REVIEW_RISK: $risk   EST_LINES: $estimate

Done when / Threat model: deliver only the recorded narrow scope below, with
server authority, privacy, stateVersion and existing rule semantics preserved.
List the actual external inputs and red-first controls in the packet after the
impact scan. Never choose a game rule, activate v1.4, or invent product intent.

Scope: $scope
Merged prerequisites verified at queue time: $deps
EXPECTED_FILES (complete candidate scope; impact scan BEFORE packet/first edit):
$paths

Packet first, within BRIEF's pre-agreement for an exact in-scope packet:
1. ALREADY_IMPLEMENTED_CHECK: search merged/open PR titles, TASK_CODE/LR-id,
   linked issue and current origin/main git log AND source behaviour. Search
   claims/running tasks. Record NOT_DONE | PARTIAL(what exists) | DONE(PR/commit).
   DONE => no PR; report and exit. PARTIAL => shrink to the missing part.
2. Claim $item under your task name in opener-claims.md before posting a packet.
   Read every applicable AGENTS.md/module.json; scan symbols/literals/paths in
   tests, verifiers, registries and pinned evidence. Put every affected exact
   path in the packet. If the scope must grow, record NEEDS-CLAUDE and exit.
3. Run the exact command below BEFORE posting the packet, BEFORE the first edit,
   and BEFORE every push. Exit 3 => WAITING-ON-#PR, choose no conflicting scope;
   exit 2 => not clear. Explain every WARN with evidence; never guess.
   $overlap
4. Post a complete packet on #1527: BASE_BRANCH=main, independent WORK_BRANCH,
   TASK_CODE, EXPECTED_FILES, SAFETY_CHECK, verification and README_IMPACT.
   This task authorizes the bounded implementation under BRIEF's packet rule.
   Any missing intent, reserved path or ambiguity => NEEDS-CLAUDE and exit.
5. Use devtools/wt.py for an isolated branch from fresh origin/main, never the
   owner's checkout. No stacks, rebase, force-push, amend, production/Railway/
   secrets/production-or-shared DB operations, or .github edits under this task. CLARIFICATION (owner/supervisor 2026-10-31): creating and destroying DISPOSABLE LOOPBACK PostgreSQL test clusters/databases through devtools/gate.py, localci/lanes.py and heavy.sh is ALLOWED and REQUIRED for applicable lanes (the prohibition covers production, Railway and any shared/non-disposable database only). Edit an AGENTS.md/module.json only if it is listed in the agreed EXPECTED_FILES (the packet decides; a listed card without an edit instruction is NOT a contradiction: omit it and say so in the packet).
6. Fix the root cause with red-first focused tests. During iteration use affected
   tests. Local verification SCALES BY DIFF TYPE (BRIEF.md section "VERIFICATION
   SCALING BY DIFF TYPE" is binding): docs-only = diff-check + doc verifiers only;
   main-sync only = merge-tree + focused tests; mobile/PNG only = focused tests,
   analyze, format, ONE full Flutter, no API and no PostgreSQL lanes; API/server
   code = affected tests + ONLY the localci lanes your changed paths select, and the
   full API suite once (heavy.sh, --maxWorkers=2) only if apps/api/src runtime or
   protocol paths changed. Time box 30 minutes; CI after Ready is authoritative.
   Report skipped mirrors as NOT_RUN (diff-type scaling), never as passed.
7. Merge current origin/main normally before push, re-run overlapcheck, verify
   local HEAD = remote branch = PR head. Open a DRAFT PR with Refs #1527, packet,
   exact verification exits, ALREADY_IMPLEMENTED_CHECK, README_IMPACT and Codex
   authorship. Do not request review. Never merge, mark Ready, re-draft, resolve
   threads or sign receipts. Never read the private receipt key.

Write $result with this compact header (at most 10 lines), then evidence:
NEEDS-CLAUDE: <PR url | #1527 comment url | one line>
STATE: PUSHED | BLOCKED | SCOPE_REQUEST | ANALYSIS_DONE | FAILED
HEAD: <40-char sha or ->   PR: <#n or ->   DRAFT: yes|no|-
FINDINGS: <id=fixed|open|declined, ... or ->
GATE: gate.py exit <code> (<n> commands) | not run (<why>)
DECISION_NEEDED: <none | exact question>
SCOPE: <unchanged | requested: exact paths>

Include root cause, overlapcheck output, files/line counts and command exits.
Post scope requests, decisions and result links as COMMENTS on #1527; never edit
its generated body. Refs #929 is for historical context only; retain old URLs.
NEEDS-CLAUDE/scope question => record the proposal on #1527 and EXIT, never wait
in a loop. End by printing DONE.

LIBRARY CHECK (mandatory, BRIEF.md '## LIBRARY CHECK'): before hand-writing any parser/matcher/generic utility, check existing dependencies and record in the result file and PR body one line: `LIBRARY CHECK: USE <lib+API> | NOT-NEEDED <reason> | HAND-WRITTEN-BECAUSE <concrete reason>`. No new dependency without its own packet.
