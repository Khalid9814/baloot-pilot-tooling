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

N1 uses the supervisor-authorized **staged completion** option. The pilot does
not yet produce the merge-record JSON, both agents' decision comments, the
independent-review JSON and the `MERGE_RECORD: <url> <sha256>` PR body line.
Existing prose PASS comments cannot safely be converted into those missing
assessments. No fabricated writer or producer-to-checker proof is claimed.
Only the additional plan-independent queue/EXT merge completion check is staged
behind `<state>/enforce-merge-record` containing exactly `enforce`. While absent,
every adapter call logs `WARN UNENFORCED_MERGE_RECORD`, and health reports a
persistent WARN in ALERTS. Invalid/symlinked markers refuse merges. Candidate
head/path protection, exact .github approval, observation, any-diff regate, the
existing exact-head review / CI / local gate shell checks, request pause/priority
and LOST_INSTALLED_PLAN remain enforced. Installed-plan completion is never
staged by this marker.

**Do not set the marker on this landing.** The supervisor may set it only after
a later writer has a real producer-to-checker end-to-end test starting with no
MERGE_RECORD body line and successful temporary-state probes of every open PR
(including the requested #1726 and #1727 bodies). This round chose staging and
does not claim those writer probes. Activation, after that evidence, is:

```sh
printf 'enforce\n' > "$pilot/baloot-state/enforce-merge-record"
```

The supervisor deliberately retains merge-slot `workspace-write prep-review`
(lesson 311) so that review can run tests. Claude P2-2 is ACCEPTED; this round
does not change baloot.sh or widen any sandbox. Signing / impersonation remains
OWNER_DEFERRED, as detailed below.

## Request publication and review precedence

All request publishers reserve, append+fsync the owner outbox, mark the question
and schedule the supervisor wake under `<state parent>/.baloot.lock`, the same
transaction lock used by baloot's final guard and SHA-bound PUT. Lock order is
merge lock then request lock. Full readiness scans run outside the merge lock.
Inside the publication transaction only the named PR is refreshed, and changes
to the local request/approval snapshot reject stale scans. Merge-lock acquisition
waits at most two seconds; a busy slot is logged for retry next watchdog tick.
Publication failure retains the pause and is logged rather than allowing an
unpublished request to silently unblock the slot.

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
that exact head. Patch-id never establishes another head's review.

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

Run `bash sup/enforcement-selftest.sh` from a clean archive of the final tree.
The kernel wrapper permits test writes only inside its own temporary root.
Fixture tests do not call GitHub or write live state. Real isolation/model probes
remain opt-in. Full test counts and exact changed paths are in the round-2 author
handoff; the supervisor re-runs the archive suite after committing.
