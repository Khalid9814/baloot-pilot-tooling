"""Self-contained task files for packet research and bounded implementation."""
from __future__ import annotations

import re
import shlex
from pathlib import Path

TASK_CODE = re.compile(r'(?im)^\s*TASK_CODE\s*:\s*([A-Za-z0-9][A-Za-z0-9-]*)\s*$')


def task_name(row, phase):
    return 'plan-' + ('packet-' if phase == 'packet' else 'impl-') + row['id'].lower()


def self_task_identities(row, name, packet=None):
    """Return only the slice, its aliases, its matched packet code and task name."""
    identities = [row['id'], *row.get('aliases', [])]
    if packet is not None:
        match = TASK_CODE.search(packet.get('body', ''))
        if not match:
            raise ValueError('matched packet is missing TASK_CODE')
        identities.append(match[1])
    identities.append(name)
    for identity in identities:
        if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*', identity):
            raise ValueError('invalid overlapcheck self-task identity')
    return list(dict.fromkeys(identities))


def self_task_arguments(row, name, packet=None):
    return [argument for identity in self_task_identities(row, name, packet)
            for argument in ('--self-task', identity)]


def task_text(config, row, machine, phase, packet=None):
    root = Path(config['paths']['tasks'])
    repo = Path(config['paths']['repository'])
    name = task_name(row, phase)
    model = ('sol' if row['model_tier'] == 'sol' else 'terra') if phase == 'packet' else row['model_tier']
    header = f'''MODEL: {model}
Read {root / 'BRIEF.md'} first.
TASK {name} — {'write the packet for' if phase == 'packet' else 'implement'} {row['id']}: {row['title']}
TASK_CODE: {row['id']}
PLAN_SLICE: {row['id']}   PARENT_ROW: {row['parent_row']}
MACHINE: {machine}
PLAN_SOURCE: {', '.join(str(root / s) for s in row['sources'])}
EST_LINES: {row['est_lines']}   LOGIC_LINES: {row['logic_lines']}
PACKET_REF: {packet['packet_ref'] if packet else 'pending complete #1527 packet; analysis only'}

P0: finish with a self-contained result and precise next-task proposal; do not idle.
ROADMAP-LIVE: post packets, decisions and results as COMMENTS on issue #1527.
Never edit its generated body. Historical #929 links stay valid.

SERENA FIRST: before source edits, activate_project with YOUR isolated worktree
absolute path, then use serena_repl read-only for definitions, references/callers
and importers of every EXPECTED_FILES module. Record 3–8 symbol counts and use
them in ALREADY_IMPLEMENTED_CHECK, impact scan and overlap decisions. Never edit
through Serena or write memories. If activation/errors fail twice, record
SERENA: unavailable (<error>) and continue with rg as BRIEF permits.

Use {root / 'devtools/wt.py'} for an isolated worktree from refreshed origin/main.
Repository reference: {repo}; NEVER edit the owner's checkout.
All commands/tools/results use absolute paths. BRIEF: {root / 'BRIEF.md'}.
Result: {root / (name + '-result.md')} (outside every repository worktree).
Before writing a packet or code, prove NOT_DONE/PARTIAL/DONE with current main
source, git history, merged/open PRs, task claims and active tasks. DONE => report
the exact existing PR/commit and exit; PARTIAL => narrow to the missing delta.
Impact-scan tests, verifier policies, source hashes and registries before admission.
Run {shlex.join([str(root / 'devtools/overlapcheck.py'), *self_task_arguments(row, name, packet)])}
with EVERY exact EXPECTED_FILES path before packet/first edit/every push.
Exit 3 = conflict, exit 2 = not clear; stop and report, never guess.

Flutter work belongs on sknana. Use /home/khalid/sdk/flutter-3.44.1 via
{root / 'devtools/wt.py'} run <name> --mobile -- flutter ... .
Never use the Windows SDK on PATH or patch SDK files. Flutter/l10n churn:
only edit agreed exact files; no unrelated formatter, generated localization,
golden, asset, lockfile or whole-app churn. If a generator needs extra paths or
would grow an oversized file, stop and post the precise scope question first.
Real-PostgreSQL tests may run on either machine: sknana has PostgreSQL 18.6 shims
in /home/khalid/.local/bin; put that path on PATH. Disposable LOOPBACK DBs only.
Use {root / 'heavy.sh'} and the BRIEF heavy/load budgets; Vitest --maxWorkers=2.

'''
    if phase == 'packet':
        body = f'''READ-ONLY ANALYSIS: the plan row is a sizing hint, not an implementation packet.
Do not edit repository source, commit, push, open a PR, or request review.
Only local analysis/result/claim artifacts and the authorized #1527 packet
comment may be written. A future agent implements after the loader validates it.

Scope hint (do not invent intent): {row['scope']}
Known candidate paths (incomplete; impact scan must make them exact):
{chr(10).join('- ' + p for p in row['paths']) or '(not yet known)'}
Merged prerequisites checked at queue time: {', '.join(row['deps']) or 'none'}

Write ONE complete packet and post it on #1527 using GitHub REST (no GraphQL).
Include TASK_CODE: {row['id']}, TASK_TITLE, PARENT_ROW, STATUS: READY-NOW,
BASE_BRANCH: main, independent WORK_BRANCH, MODEL, MACHINE, exact EXPECTED_FILES,
Done when / Threat model, ALREADY_IMPLEMENTED_CHECK, impact evidence,
SAFETY_CHECK, verification commands, README_IMPACT and overlapcheck evidence.
Stay within the row's stated scope; BRIEF pre-agrees an exact in-scope packet.
If dependency/scope/owner intent is unresolved, post a decision/scope question
instead of a READY-NOW packet. No game-rule choice or rules activation.
Save the returned #1527 comment URL in the result. Never manually queue or
start the implementation: the loader observes the packet on a later cycle.
'''
    else:
        body = f'''PACKET SCOPE AGREEMENT: {packet['packet_ref']}
This task authorizes ONLY that complete packet's exact in-scope implementation
under BRIEF's pre-agreement. Read the comment and all applicable AGENTS.md,
CLAUDE.md, .codex/REVIEW_POLICY.md and owning module.json before edits.
The assigned MACHINE above overrides old API-only host hints in the packet;
both machines support PostgreSQL 18.6. Flutter remains sknana-only.
Preserve every restriction/verification requirement in the packet below.
If paths or intent must grow, post the precise scope request on #1527 and exit.
Merged prerequisites checked at queue time: {', '.join(row['deps']) or 'none'}.
No stacks. Branch from fresh main after predecessors merge. Root-cause fixes
and meaningful red-first targeted tests. Local verification scales by diff type (BRIEF.md VERIFICATION SCALING BY DIFF TYPE is binding; docs-only/main-sync/mobile-only run no PostgreSQL lanes, no full API, no gate --full; time box 30 min; CI after Ready is authoritative).
Open a DRAFT PR only, Refs #1527; no review request or @codex review comment.
Never mark Ready, merge, re-draft, resolve threads, force-push, rebase or amend.
The no-review-request rule in this task overrides older packet/BRIEF phrasing.
Verify local HEAD = branch HEAD = PR head. Preserve rules_version/stateVersion,
server authority, hidden information and dormant gates; no production/Railway/
secrets or shared-database operations, no unapproved .github edits.

----- COMPLETE PUBLISHED PACKET (bounded scope, not completion evidence) -----
{packet['body']}
----- END PACKET -----
'''
    return header + body + f'''
Write {root / (name + '-result.md')} starting with this compact header:
NEEDS-CLAUDE: <PR URL | #1527 comment URL | one line>
STATE: PUSHED | BLOCKED | SCOPE_REQUEST | ANALYSIS_DONE | FAILED
HEAD: <40-char sha or ->   PR: <#n or ->   DRAFT: yes|no|-
FINDINGS: <id=fixed|open|declined, ... or ->
GATE: gate.py exit <code> (<n> commands) | not run (<why>)
DECISION_NEEDED: <none | exact question>
SCOPE: <unchanged | requested: exact paths>

Then record SERENA evidence, overlapcheck output, files/line counts, command
exit codes, blockers and a precise NEXT_TASK proposal. End by printing DONE.
'''
