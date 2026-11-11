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

## Round 4 producer and enforced landing

At landing, merge-record completion is **ENFORCE by default**, including when
no plan has ever been installed. An absent `enforce-merge-record` marker means
enforce. Existing explicit `enforce` is compatible. Invalid, empty, unreadable or
symlinked markers refuse merges. Installed-plan checks remain enforced.

`mergegate.sh` calls `sup/merge_record.py --produce` after the exact-head bot and
Claude review gates and before final-state description publication and the final
all-checks wait. `sup/merge_producer.py` translates the evidence already collected:

- The newest fetched exact-head Claude cloud verdict must be PASS.
- Codex must have a real posted exact-head pre-review APPROVE, head-bound slot
  review APPROVE, or completed clean bot state/receipt. Disabled-review
  placeholders and local APPROVE markers alone never count.
- The slot's current-head assessment carries the actual Codex assessment text,
  both original review references, changed-file scope and author PR-body digest.
  Its identity is explicitly the pilot merge slot, not an invented human/model
  session. It is an author assessment, separate from the Claude review.
- Published decision JSON identifies itself as an attributed translation, with
  source URL, comment ID, update timestamp and content digest. Claude's normalized
  independent review retains that same source and finding digest. The checker
  re-fetches original sources as well as JSON documents; editing the original
  prose invalidates completion even if the translation is unchanged.
- A published merge agreement records the exact scope/head and both decisions.
  Installed-plan packet agreement verification still runs independently; this
  merge agreement does not create supervisor packet admission or owner approval.

The producer saves `state/merge-assessments/<pr>-<head>.json`, with no new human
step. The writer validates it, fetches both published source decisions and
independent review, deduplicates JSON publication, PATCHes the PR body with one
`MERGE_RECORD: <url> <sha256>` line, and checks the published round trip. Local
JSON and receipts remain under `state/merge-records/`. `.github` approval is
carried only from the existing exact-head ledger-bound marker, and is verified
by the final checker. No approval is manufactured.

Both merge-record and final-state body edits precede the final all-checks wait.
A body mutation invalidates the wait receipt before PATCH; the slot yields at
least one tick, then fetches and judges every check/workflow run on the final
head. Queued/in-progress, failed, unreadable and missing required checks hold
or send back through the existing gate. Idempotent retries do not edit the body
again. The final completion checker, owner-request guard and SHA-bound PUT stay
under the same merge lock. A new-head review is always required.

The marker is only an **emergency kill switch**. To temporarily bypass the
additional independent completion/writer requirement, explicitly write:

```sh
printf 'staged\n' > "$pilot/baloot-state/enforce-merge-record"
```

While set, `health_invariants` reports persistent **CRIT
UNENFORCED_MERGE_RECORD**, and the merge path logs CRIT on bypass. Other gates,
including installed-plan completion, remain enforced. To restore default
enforcement, remove the marker; no activation milestone or staged rollout is
required. Do not set `staged` for ordinary landing.

The supervisor must run this read-only publication probe on an OPEN PR whose
current-head reviews have passed (example #1726; substitute an open passing PR
if it has since merged). It reads GitHub and writes only a fresh temporary state
folder; the publication overlay permits network GET only. Expected rc **0** and
`DRY-RUN producer/writer/checker PASS; GitHub writes: 0`:

```sh
python3 /home/khalid/work/sol-wt/sup/merge_record.py --produce --dry-run --pr 1726 --state "$(mktemp -d /tmp/sol-fix4-live-probe.XXXXXX)"
```

This runs the real producer and writer with local simulated comment/body writes,
then the writer's real `merge_document`/published-source round trip. It does not
claim full live completion (local heavy-gate archives/owner evidence may be absent
in the fresh directory), nor prove actual GitHub writes. The fixture regression
additionally runs the real completion checker against a temporary Git graph and
stubbed GitHub, starting with raw real-shaped comments and no assessment/JSON
inputs. The sandbox has no GitHub; live probe execution belongs to the supervisor.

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
