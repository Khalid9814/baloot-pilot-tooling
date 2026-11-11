# PILOT-ENFORCE-0B..0E — Sol author design and deferred-risk record

This source is declared in `sup/tooling-index.py` and the checked-in source
inventory. The supervisor must also add `sup/enforcement-fix1b.md` to the tooling
policy allow list and force-add this previously ignored file when committing.
This document is author evidence, not an independent review.

## Round 2 dispositions and installation sequence

The supervisor explicitly accepts the initially uninstalled plan state. The plan
is installed only after PILOT-ENFORCE-0 is VERIFIED, in the owner-approved
sequence. Before that installation, roadmap admission, freeze, planned scope,
named plan completion and ruleset execution are unavailable. `UNINSTALLED_PLAN`
is logged and reported as WARN through `health_invariants` into `ALERTS.open`.
This is NON_ACTIONABLE BY DESIGN for this round. After a valid plan is observed,
loss or invalidity fails closed with CRIT / `LOST_INSTALLED_PLAN`; installing or
removing unrelated feature markers cannot override that refusal.

## Round 5 completion, publication and safe landing

Merge-record enforcement defaults to **staged**, pending a successful supervisor
live probe. An absent marker and an explicit `staged` marker both emit persistent
**CRIT UNENFORCED_MERGE_RECORD** through health and the merge path. Explicit
`enforce` activates completion; invalid, empty, unreadable or symlinked markers
refuse merges. Installed-plan completion and candidate/owner gates remain active.
An existing `enforce` marker must be set to `staged` on landing until the probe
passes; removing it also restores the staged default.

`mergegate.sh` runs the producer/writer with the actual temporary Git repository.
Before any evidence comment or record body edit, the writer copies completion
state, builds documents in its GET-only publication overlay, and invokes the
real `merge_enforcement.py merge --require-completion` entry point, including
`Completion.merge_ready`. A failure leaves GitHub untouched. Success permits
fetch-first deduplicated publication. Both record and final-state body edits
still precede the asynchronous all-checks wait and the final SHA-bound checker,
owner-request guard and merge PUT. The preflight does not waive the final check.

Completion scope is the PR's paginated GitHub changed-file list. A machine-readable
packet/plan list, when present, must cover that list. Prose EXPECTED_FILES is
retained verbatim and never parsed. The assessment scope must match the real diff.
Plan-independent owner evidence recovers the fourteen seed definitions from
`owner-answers.chain.tsv`, pins them to owner-ledger-chain.py's fixed SEED_HEAD,
and verifies the entire current ledger inventory and chain. No plan seed is
required. The exact chained standing merge-slot GitHub-CI decision (owner message
2026-11-09T15:57:53Z, ledger span 2195) is an accepted local gate basis; full
current-head CI is still required by completion.

For pre-plan/queue work the record is explicitly a merge-slot translation of
existing exact-head reviews. It publishes source URLs, IDs, timestamps and hashes,
never the original Codex comment text or its @ mentions. First Codex verdict wins
within a comment. The newest head-bound comment is selected before testing PASS;
a newer BLOCK, unfinished review or placeholder revokes older PASS. The checker
also resolves the latest source when consuming a published translation.

For plan-admitted PRs the producer **does not synthesize artifacts**. It requires
the existing author MERGE_ASSESSMENT (body or retained JSON), exact head/task and
objective, `author_assessment.complete`, `head`, actual `scope`, nonempty
`assessment_text`, and `authored_by` equal to the PR author's login. The agreement
reference must hash to the actual packet `agreement.md` validated by the existing
packet-agreement callback, including both assents. Both published decisions must
be `kind: pilot-merge-decision`, with PR/head/model/PASS, slice_id and objective;
a translated `pilot-review-decision` is insufficient. These are content/provenance
bindings; signing and authenticated agent identity remain OWNER_DEFERRED.

Lesson 325 is carried into collect_row: slot entry for an approved .github draft
requires up-to-date ancestry, review PASS and no completed failing check. Skipped
required contexts do not prevent entry; Ready/final merging still requires every
required context to succeed. The same rule sets approved-slot priority.

### Supervisor live proof and activation

Use an OPEN, up-to-date PR with exact-head reviews PASS, green CI, and any required
exact .github approval. This one command copies state/ledger/chain into a fresh
temporary directory, clones Git locally, installs a gh shim allowing only GET,
and runs producer -> writer (dry-run) -> the REAL merge_ready:

```sh
bash /home/khalid/work/sol-wt/sup/merge-live-probe.sh "$PR" "$product_repo" "$pilot/baloot-state" "$tasks"
```

The script prints its temporary directory. The full completion command it runs is
(the script has exported the guarded PATH and copied evidence environment):

```sh
python3 "$sup/merge_enforcement.py" merge --probe-evidence --require-completion --repo "$probe/repo" --state "$probe/state" --plan "$probe/tasks/master-plan.json" --pr "$pr"
```

`--probe-evidence` runs the producer and writer inside a local publication overlay,
then calls this real entry point **without** `--probe-evidence` and **with**
`--require-completion`, so staged cannot produce a false successful probe. Expected
rc **0**, `Completion.merge_ready) PASS; GitHub writes: 0`, and no blocked.log.
No live-state writes or GitHub mutations are allowed. The local fixture tests
exercise this exact shell command with captured state and a temp Git/API adapter;
this author has not proved a live GitHub PR. The supervisor owns that live proof.

Only after that probe passes, activate with this one line:

```sh
printf 'enforce\n' > "$pilot/baloot-state/enforce-merge-record"
```

To restore staged, write `staged` instead; health emits CRIT until explicit enforce
is restored. Retain the probe output and the exact tested PR/head with the landing
record. Local regressions include 97 real taken and 8 queued packets, real gate
records/logs and the full real owner ledger/chain, captured via /tmp; only archive
path prefixes were relocated. Hashes and provenance are in
`sup/tests/fixtures/enforce5/capture.json`. No regression reads live state.

The supervisor deliberately retains merge-slot `workspace-write prep-review`
(lesson 311) so that review can run tests. Claude P2-2 is ACCEPTED; this round
changes the evidence publication path in baloot.sh without changing its sandbox. Signing / impersonation remains
OWNER_DEFERRED, as detailed below.

## Request publication and review precedence

All request publishers reserve, append+fsync the owner outbox, mark the question
and schedule the supervisor wake under `<state parent>/.baloot.lock`, the same
transaction lock used by baloot's final guard and SHA-bound PUT. Lock order is
merge lock then request lock. Full readiness scans run outside the merge lock.
Inside the publication transaction only the named PR is refreshed, and changes
to the local request/approval snapshot reject stale scans. Merge-lock acquisition
waits at most two seconds; a busy slot is logged for retry next watchdog tick.
The publisher saves a durable delivery descriptor before appending the outbox.
The independent `request-delivery.py` watchdog step retries publication/wake at
60, 120, 240 seconds, then exponentially up to one hour, without waiting for an
asker or collector. Timeouts and nonzero wakes remain pending. A health WARN
appears on the first failure and CRIT after three failures; success clears it.
An outbox token deduplicates append after crashes, and retired requests are not
re-woken. The merge lock prevents retirement/PUT from interleaving with delivery.
An ordinary error before durable intent releases the reservation immediately.
If the process dies between reservation and intent, the independent watchdog
releases the active no-intent reservation under both locks, raises CRIT, and
allows the same head to be requested again (without retiring it). Durable pending publication retains the pause and retries
rather than silently waiting twelve hours. The two-second reservation lock wait
(N11) is still a bounded defer; changing the full tick lock lifetime is deferred.

The .github asker is a separate watchdog command, so an owner-ask scan error
cannot suppress it. Its reservation uses only the named candidate, recorded
pause/successor and recorded approval holders; it never needs a full open-PR
readiness scan. Its final target refresh binds the question to the same head and
.github diff. File sets at the GraphQL limit are fetched with REST pagination;
the 200-PR list limit also falls back to paginated REST. A per-PR read failure
marks only that PR unready/held; an unreadable active pause is retained until
fresh evidence or TTL. Required-context inventory failure refuses collection.

Verdict precedence uses GitHub `created_at`, with comment id as a tie breaker.
Editing an older PASS cannot supersede a newer CHANGES REQUESTED. Fetches bind
PR, URL, id, account and UTC timestamps. `review.sh --mark` stores six columns:
`pr head patch-id url id updated_at`. Edits after marking require a new mark.
Legacy three-column rows now expire and force a fresh fetched mark/review for
that exact head. The collector tries a fetched re-mark before its slot/done/head
shortcuts, so a legacy three-column row becomes six columns without requiring a
new review dispatch. Pending-PASS markers skip the shortcut. Migration and fetched
marking also require a complete resolved-thread inventory; unresolved or truncated
thread lists never re-mark a PASS. Patch-id never establishes another head's review. Both
`/pull/<n>#issuecomment-<id>` and `/issues/<n>#issuecomment-<id>` URLs are accepted;
GitHub `issue_url` must still name exactly that repository and PR number.

OWN-MERGE completion binds the owner item to its READY_FOR_OWNER_MERGE target
(or its named target), PR identity and any explicitly declared PR number, before
checking exact-head owner approval, merged state and main first-parent proof.

## Observation, blocked locks and supervisor lifecycle commands

The first observation with this lifecycle seeds `enforcement-observe-installed`
and `merge-observed-main` to current main. It discards only legacy pre-landing
outside alerts, whose history predates slot journaling. Future outside movement
accumulates commits in a CRIT alert; ordinary observations do not erase it.
Slot merges continue to journal their exact squash SHAs.

After verifying an intentional owner merge, the supervisor acknowledges the
current fetched main with the following command. Fetch and run observe first;
`--main` must equal that `origin/main`. The reason must identify the actual owner
merge and its ledger evidence. This writes an audit history before clearing the
outside alert and rebasing its marker. Later movement is still detected. It does
not clear plan freeze/audit-binding violations or authorize a merge.

```sh
python3 "$pilot/sup/enforcement-admin.py" ack-owner-merge \
  --state "$pilot/baloot-state" --repo "$product_repo" \
  --main "$verified_main_sha" --reason 'Supervisor acknowledged owner merge #N; ledger:<UTC>'
```

`Locks.recover` writes a durable reminder after 24 hours of BLOCKED/HARD_LIMIT,
including the holder, frozen path and all waiting slices. The separate watchdog
`plan-reminders.py` consumes it: posts to #1527, schedules a direct supervisor
wake listing frozen slices and writes a health WARN visible in ALERTS. Content
markers in fetched #1527 comments deduplicate a retry after posting but before
local acknowledgement; a failed wake is retried separately. A continuing block
gets a new reminder after another 24 hours. Resolution clears the health alert;
reminder delivery itself never releases locks.

For an **intentional plan uninstall**, the supervisor first stops plan work and
moves the installed plan away under the owner-approved sequence. With the plan
path absent, explicitly reset the installed lifecycle latch:

```sh
python3 "$pilot/sup/enforcement-admin.py" uninstall-plan \
  --state "$pilot/baloot-state" --repo "$product_repo" \
  --plan "$tasks/master-plan.json" --reason 'Supervisor intentional uninstall; owner decision <reference>'
```

The command refuses while the plan exists or the merge slot is busy, records an
administrative audit event and restores the loud UNINSTALLED_PLAN WARN. It does
not touch any other gate or the merge-record marker. Reinstallation automatically
re-arms loss refusal. These two commands are supervisor-only by workflow; no
cryptographic supervisor identity is claimed.

## Open owner-deferred finding: reviewer/supervisor impersonation

Status: OWNER_DEFERRED, owner decision 2026-11-11: «نأجل التوقيع، الخيار 1، ونمشي».
Terra P1 agent-written reviewer/supervisor evidence and Claude P2-6 identity
provenance remain open as to identity. Same-account agents can fabricate reviewer
identity/instance fields, supervisor role/assents, collector state and matching
GitHub comments. Source metadata, hashes and head binding prevent stale or
substituted evidence from passing unchanged; they do not prove which agent
operated that account. PURE_SPLIT and LOCK_SUPERSEDED role assertions retain this
residual risk. No signing, key handling, signer registry or new identity
prerequisite is introduced. Only the owner may reserve/hold keys for a future
follow-up. This author does not certify independent review of this work.

## Landing and verification

Do not overwrite the live uncommitted prep.sh lesson-322 edit. This round leaves
prep.sh unchanged; the supervisor preserves/merges that hunk three-way on landing.
Legacy empty `reviewed`, pid-only `approved-<pr>` and three-column `sup-reviewed`
records force fresh exact-head review evidence. Any-diff re-gating remains live,
including overlap with owner GitHub-authoritative local-heavy skips; this is the
previously documented case-e behavior, not a new waiver.

At landing migrate already-reviewed open PRs once (only current-head fetched
PASS comments are marked; `--mark` fetches again to close races):

```sh
python3 "$pilot/sup/review-migrate.py" --state "$pilot/baloot-state" --repo "$product_repo"
```

Run `bash sup/enforcement-selftest.sh` from a clean archive of the final tree.
The kernel wrapper permits test writes only inside its own temporary root.
Fixture tests do not call GitHub or write live state. Real isolation/model probes
remain opt-in. Full test counts and exact changed paths are in the round-2 author
handoff; the supervisor re-runs the archive suite after committing.
