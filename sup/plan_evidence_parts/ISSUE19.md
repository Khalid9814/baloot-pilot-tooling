# A5-12: mutation outcomes and Ready receipts

This is an explicit behavior change, including moving the existing rerun body
out of merge_slot to keep its source below 600 lines. It does not change merge
approval, owner authority, plan enforcement, or CI qualification requirements.
The original baloot extraction ranges, parent hash and original bytes remain
verifiable through a separate, reversible behavior revision.

`merge_slot.run(argv)` remains the injection seam. Reads use the established
runner. Only its rerun/Ready mutation forms use the typed API transport; Ready
uses the corresponding GraphQL operation with the current server node ID.

Both public mutation entries fence before opening a journal/lock when
BALOOT2_SHADOW is absent or not exactly0. The transport repeats the fence before
any subprocess or node-ID lookup. Suppression is a refusal, never a successful
Ready acknowledgement. The fake transport fixtures opt in explicitly only while
all remote effects remain mocked; production defaults remain shadowed.

The persisted action identity includes repository, PR, head, action/purpose and,
for reruns, workflow ID plus original attempt. Before transport an uncertain
reservation is fsynced. Crashes both before and after sending are consequently
observe-only; an exit code, generic exception, CLI error string or successful
process exit is never proof that GitHub accepted or rejected an operation.

A complete GitHub HTTP 429 refusal envelope without GraphQL execution errors
proves transient refusal. At most three dispatches are
allowed, with a minimum 60-second backoff and a fixed 900-second deadline.
Retry-After starts at response_received_at, sampled after transport, without
changing the action's original deadline. The default clock is sampled at both
reservation and receipt; a backward wall-clock sample is clamped to reservation
time. Explicit now= is a frozen fixture instant for the whole dispatch, not a
production clock override. Slow-transport fixtures patch the default clock with
separate reservation/receipt observations. Retry-After is honored within the fixed
deadline. Other explicit 401/403/404/422
responses are nonretryable refusals. All 5xx, malformed/partial responses,
timeouts and lost responses are uncertain, including a 5xx that mentions rate
limiting. Every GraphQL execution error is uncertain, including RATE_LIMITED
with null or absent data and with or without a path: a nested result error may
propagate after the mutation committed. The protocol intentionally does not guess that a 403 is transient.

A server acceptance response only establishes the transport outcome. Rerun
qualification still requires observing exactly the owned next attempt, and
Ready qualification still requires the shared exact-head ReadyForReviewEvent
receipt, with final PR head/state reread. Another actor's transition after a
proven refusal cannot be claimed. A cached receipt must match the task; Ready
cannot report success while the target is draft. A rekick must replace its
previous Ready event, not reuse that event while GitHub visibility catches up.

Retries after definite refusal recheck the relevant idle-workflow boundary.
Ticks and observations do not consume attempts or change deadlines. Legacy
requested/touched records migrate to uncertain, not retryable. Expired records
produce a stable `ESCALATE-mutation-<identity-digest>.json` requiring supervisor
reconciliation. Read failures do not hide an already expired pending journal.
A late exact observation clears only that action's escalation. No automation
clears the journal to gain another attempt or turns uncertainty into a code round.

Normal Ready keeps its existing shell bot/thread checks; it does not add the
post-CI published independent-review requirement that would create a cycle.
Python also checks current merge turn, candidate admission, current-base ancestry
and resolved threads. Recovery and webhook rekick additionally retain the fresh
published independent review gate. This distinction predates this fix.
Normal requests pending after transport are reconciled by the same journal,
not converted into a recovery undo/ready cycle. Pending rekicks are resumed
before an older Ready receipt can short-circuit recovery. Under the same mutex,
an unfinished reservation owns its PR/head across all purposes. Switching mode
cannot create a second journal budget: conflicting normal/rekick requests refuse,
while recover follows the existing owner. Empty abandoned journals do not select
a purpose, and a crash after receipt publication still completes the original
journal before another purpose can start.

The unrelated draft-only prep/disposition transitions remain unchanged; they do
not emit ready_for_review or qualify CI. No new root CLI entry, deployment,
model call, runtime mount, profile, Scope admission, governor or health policy
is introduced. The new fixture tests run only in hosted CI; static validation
here is not runtime qualification or evidence of production execution.
