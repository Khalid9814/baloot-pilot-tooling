# Local pipeline conductor

Owner order 2026-10-31. This directory is outside the repository. There is no PR
or review request for this tooling. Python executes the policy mechanically; it
does not call an LLM. Workers launched through the existing run.sh are separate
implementation tasks.

## Run and control

Requires Python 3.12, the installed PyYAML (6.0.1), authenticated `gh`, OpenSSL
for **public-key verification only**, and the existing local tools in the
playbook. No installation or credential output is needed.

```bash
python3 /home/khalid/work/codex-tasks/conductor/conductor.py --dry
python3 /home/khalid/work/codex-tasks/conductor/conductor.py --disposition <task-or-alert-id> --note "decision and evidence"
python3 /home/khalid/work/codex-tasks/conductor/conductor.py
python3 /home/khalid/work/codex-tasks/conductor/start.py
python3 /home/khalid/work/codex-tasks/supervise.py
python3 /home/khalid/work/codex-tasks/conductor/stop.py
```

`start.py` starts the named dispatcher and conductor and prints their explicit
PIDs. PID files are `dispatcher.pid` and `daemon.pid`; logs have the same names
with `.log`. The loop runs on khalidWorks at a five-minute start cadence, with a
daemon lock and a separate cycle lock. An overlong cycle never overlaps another
cycle. `stop.py` verifies `/proc/<explicit PID>/cmdline` before SIGTERM; it never
uses pattern kills. These detached loops run for this login/host lifetime;
run start.py after reboot. Starting it twice preserves the existing processes.

```bash
touch /home/khalid/work/codex-tasks/conductor/PAUSE
# Resume only when the stop condition is resolved:
rm /home/khalid/work/codex-tasks/conductor/PAUSE
```

PAUSE blocks new conductor comments/queues, the dispatcher and direct run.sh
launches. It does not terminate existing workers. Monitoring output/state can
still be written. A paused cycle skips API reads and reports counts unavailable,
rather than inventing current merge statistics. Dry runs do read-only API and
overlap checks and write `ACTIONS.dry.md`; they never alter durable conductor
state, task files, queues or GitHub. A real cycle overwrites `ACTIONS.md`.

## Policy and admission

Edit `playbook.yaml` for instructions, priorities, limits, owner-only alert kinds,
approved .github work, deferred findings, thresholds and reporting policy. The
approved .github list records human permission; **no .github task is auto-fed**.
Owner decisions, root AGENTS.md/CLAUDE.md, docs/agents, production/Railway/secrets
and DB operations remain reserved. Module AGENTS.md files follow the explicit
playbook path rules. Already-decided, scoped sensitive code can use MODEL sol; the worker
must stop at any rule ambiguity. No scope is inferred from a broad LR row.

`backlog.json` is the normalized union of plan100-final.md, plan-extra-table.md
and optional plan-all929-table.md. It contains IDs, titles, dependencies, paths,
machine, model tier, risk, estimate, status, source lines and admission reason.
Local `#2` references in the first plan mean row 2; `@#1506` means GitHub PR 1506.
READY-AFTER dependencies need actual `merged_at`, never a closed PR or a stale
tracker status. Unknown prose prerequisites, held/WIP rows, incomplete exact
paths and conflicting plan scopes stay held. First-slice and broad LR rows are
coalesced without treating the entire LR feature as delivered.

Admission checks merged/open PR scope IDs, existing task files, claims and
state.json. Dependency and duplicate reads finish before overlapcheck is run on
every exact candidate path. Exit 3 skips the scope and tries the next candidate;
exit 2 stops **all** cycle actions. WARN requires a human's recorded disposition;
it is never automatically converted into CLEAR. Selected scopes cannot overlap
one another or a live conductor reservation. Both running tasks and pending
queue entries consume the 6/4 machine slots. Unknown/stale sknana capacity gets
zero free slots. The existing external sknana link consumes `sknana.queue` and
must report its active task names in `sknana.heartbeat`.

Workers receive templates/opener-or-impl.md, with the row's MODEL, packet-first
instructions, ALREADY_IMPLEMENTED_CHECK, impact scan, exact overlap command,
main-only draft PR, no review request and BRIEF's compact result header. The
mechanical duplicate check is conservative; proof of source-level behaviour is
the worker's mandatory first step, before any packet or code. DONE produces no
PR and PARTIAL reduces the packet. A historical task/PR reservation is never
automatically recycled; a deliberate new scope needs its own distinct row ID.

## PR state and review requests

Every open PR appears in `pr-states.json`. States are DIRTY, STALE_REVIEW,
CI_RED, BOT_RUNNING_STUCK, REVIEW_PASS_BOT_MISSING, DRAFT_NEEDS_REVIEW, DRAFT_REVIEW_PASS,
READY_CI_RUNNING and MERGE_ELIGIBLE. Additional fields preserve actual blockers
even when a higher-priority state applies. MERGE_ELIGIBLE is an observation,
never an authorization or action.

Claude PASS must bind the full current SHA, from an allowed login and Claude
attribution (or a reviewer receipt). The two independent-review headings and
Head reviewed/Reviewed head labels are accepted from the configured reviewer;
a later review of another head cannot replace an existing current-head verdict.
MERGE_ELIGIBLE additionally requires the
existing Ed25519 receipt's signature verified by receipt_signature.py using
**claude-receipt.pub only**, the bot's explicit completed/clean marker, zero
non-deferred threads, mergeability=true, a Ready PR and required CI green.
`has_unresolved_findings` takes precedence over sticky `has_any_findings`; a
running/null summary is never clean. Only explicitly authorized F1/F5/F6/N2/N5
thread deferrals are waived. Evidence can live inside the thread, in the PR's
OWNER_DEFERRED comment with its exact discussion reference and #1517, or in an
owner-authored #1517 record linking that thread to this PR (including the
u&"TimeZone" remainder). No thread is resolved and no finding is called fixed.

Required-check selection matches baloot-autopilot/lib.sh (the available Baloot
merge gate; the separately named mergegate.sh belongs to Aqar and is not used):
ruleset 18533694 provides contexts and app pins, with the same numeric fallback
pins. Pick the latest same-head/context/app by started_at-or-created_at then ID,
and accept **success only**. For Ready PRs, bind check suites to workflow creation
after the latest ready_for_review event first; late draft runs cannot supersede
authoritative Ready runs. Unknown evidence is pending, never green. No Aqar
workflow/CodeQL dispatch requirement is imported into Baloot.

The review-request GitHub write is an attributed `@codex review — exact head <40 SHA>`
comment. It needs exact-head Claude PASS plus a missing bot review or running
bot older than 60 minutes. At most the initial request plus **two** re-requests
per head, at least 60 minutes apart, accounting for existing exact-head requests.
The head is re-read before posting. Intent is persisted before POST so an
ambiguous API failure cannot cause an immediate duplicate. No merge, Ready,
re-draft, thread resolution, receipt signing, dispatch or secret-reading API is
implemented.

## Reports and compatibility

ACTIONS.md starts with SUMMARY: merge counts, slots, merge eligibility, current
Claude-review waits, bot waits and dirty PRs. ACTIONS shows at most 15 immediate
P0/P1 Claude actions, sorted by priority then freshness; inactive PRs share one
line. Automatic queues/requests and bot/CI waits remain observations in
state.json. OWNER contains only open configured owner_only kinds in Arabic,
groups the same question, and shows at most 10 P0/P1 items. A separate LATER line
counts lower-priority work and overflow. Merge counts use Riyadh calendar day/current clock hour;
rolling 60 minutes is also shown, against 5/hour. Worker scope/decision headers,
silent exits, idle capacity, stale heartbeat, >90-minute inactive PRs, dirty/red
PRs, quota, loops, long/stalled tasks and token burn are included.

`dispositions.json` records task/plan ID -> `{at, by, note}`. The CLI records a
local disposition atomically without a cycle or GitHub write; `silent-`, `scope-`
and other alert prefixes map back to the task. A result newer than its disposition
reopens the task. Later successor packets/results (letter revisions, added
numeric suffixes, split tasks and explicit continuations) and later owner-account supervisor
replies citing the result's #1527 or historical #929 request also retire the old result alert.
Unrelated replies, independent numbered roadmap items and earlier evidence do
not. A fresh nonempty `-last.md` or
`-result.md` suppresses silent-exit alerts for that execution; it does not by
itself clear an outstanding decision. Dry cycles never alter dispositions.

The conductor imports watchdog.check(), which wraps idlecheck.check(), and
sets their thresholds/state paths from the playbook. Dry signal checks use
temporary state. Raw repeating tool arguments and API stderr are withheld.
supervise.py now imports the cached conductor report while preserving
CHANGES/NO CHANGE and result/head deltas; it makes no duplicate GitHub calls or
review requests. feeder.sh delegates to dispatcher.py. run.sh shares a launch
lock, reads its limit from the playbook and checks PAUSE. Queue writes/consumption
share feeder.queue.lock; existing jobs are not stopped. Original versions of
these three wrappers are in evidence/*.before.

## ROADMAP-LIVE (#1527)

`tracker.py` reads all pages of #1527 and the still-open #929 archive, newest
comments first, and deduplicates comment IDs. Failure or malformed evidence from
either issue stops cycle actions. Packet-age overlap checks use the same stream.
supervise/idlecheck consume the conductor observations through their existing
wrappers; they do not fetch a second, archive-only comment stream. New task
packets, scope requests, decisions and result links belong in #1527 comments;
new PR bodies use `Refs #1527`. `Refs #929` and old URLs preserve history only.

At the end of a successful live cycle, `../roadmap_live.py` generates the #1527
body from that cycle's rows, complete PR snapshot and exact-head classifications.
It rechecks open PR membership and heads before publishing. Dry, paused and
failed cycles do not publish. A separate lock and durable `last_attempt_at` in
`roadmap_live.json` limit attempts (including failures) to once per 600 seconds.
The standalone `../roadmap_live_loop.sh` remains compatible with the same lock
and gate; the old loop PID was retired when conductor integration was installed.
Optional generator failures are reported without changing the cycle's success.

The view shows each open PR's conductor state, eight-character head and remaining
dependencies/gates, with #780, rules v1.4 and design first. Dependencies include
explicit PR fields and the latest trusted owner merge-order declaration; Refs
and NEXT_TASK mentions never create a dependency. `اليوم` counts merges
by Riyadh calendar hour. `يحتاج المالك الآن` includes decisions only, filters
seed/CLI dispositions and approved items, and groups identical questions. Later
owner-account `OWNER DECISION(S)` comments can retire reporting rows only when
their structured answer explicitly identifies the scope (including slash IDs
or cancelled replacement families). Unsupported/conditional prose stays open.
This projection never rewrites dispositions or grants task execution authority.

Bodies and generated comments are limited to 60,000 characters. Oversized track
tables move to marked pinned comments, updated in place and linked from the
body. Ambiguous duplicate markers, unexpected authors, unsupported data and an
oversized core prevent publication. The generator alone updates #1527; it never
creates another issue, edits #929, or truncates the body. An ambiguous write is
counted as an attempt and is not immediately retried.

Additional verification: `python3 ../roadmap_live.py --dry` (read-only),
`python3 -m py_compile ../roadmap_live.py ../devtools/overlapcheck.py`, and
`bash -n ../roadmap_live_loop.sh`. Official GitHub REST documentation consulted:
[issue comments, pagination, updates and pinning](https://docs.github.com/en/rest/issues/comments),
[issue body updates](https://docs.github.com/en/rest/issues/issues).

## Tests and evidence

```bash
cd /home/khalid/work/codex-tasks/conductor
python3 -m unittest discover -s tests -v
python3 -m py_compile *.py
bash -n ../run.sh ../feeder.sh
```

Fixture JSON covers PR states, same-head/context/app selection, late
draft CI, merged dependencies, owner holds, no duplicate launches, slot/path
reservations, stuck threshold and request cap, de-duplication, locks, PAUSE,
dry-run, partial GraphQL errors and fail-closed reads/POSTs. The final task result
records test exits, installed explicit PIDs, dry/live evidence and ACTIONS.md.

Documentation consulted through Context7: GitHub REST API `/websites/github_en_rest`,
check-runs filter=all/pagination, required_status_checks integration_id and
rulesets. The installed local Baloot gate code was read directly. No repository
file is edited by this installation.
