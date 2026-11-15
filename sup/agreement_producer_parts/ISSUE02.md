# Issue 2: agreement and plan boundary repairs

The approved repair12 sequence is strictly sequential. Only one implementation
PR is open at a time; all Issue 2 deliveries finish before Issue 4 starts.
The original A1 audit and UNITS.md were read from the owner's khalidWorks device
on 2026-11-15. No operational state or secrets were copied.

The first delivery addresses these behavioral defects, separately from the
previous structural extraction:

- A1-13: advisory `agreement-producer.py --next` enters the same plan-remedy
  reservation, authoritative-host check, governor, input refresh and retry policy
  as prep. It scans past blocked early requests and executes at most one action.
  Explicit subprocess adapters/config remain attached to the child invocation.
- A1-06: an unchanged owner-decision wait checks the current verified selection.
  Its exact candidate-bound receipt enters the attempt identity, so a new valid
  answer resumes once, while an unrelated ledger update does not grant a retry.
- A1-15: the owner receives the complete exact A/B proposals and deterministic
  differences before canonical choice buttons. The key binds the manifest and
  proposal digests; context bytes, payload digest and confirmed message IDs are
  durable before the next part. Uncertain delivery blocks replay, and an old
  context-free intent cannot count as a completed disclosure.

`method-behavior-revisions.json` explicitly records the ask-method behavior
change against the original extraction hash. The large historical owner method
certificate stays byte-identical. This is not a claim that changed methods still
have their original semantics. Public entry certificates record the reviewed
entry revision while preserving original function/body identities.

Hosted regression cases are in test_issue02_scheduling.py and
test_owner_selection_context.py. Existing assertions are retained. Runtime
qualification belongs to GitHub CI; local verification is limited to AST,
source certificates, shell syntax, shipped size policy and patch checks.

A1-14 followed in merged PR62, head c14c5bac7c009b0b54bf7e5b103ad19c5665973c,
with GitHub Codex review and successful qualification run 43653885155 (2771 tests,
20 selftest checks and 26 E2E seams). Its initial receipt-closure omission was
fixed before merge without deleting the failing assertion. The merge tree was
verified at 08f68c281ddf5ae0839249c6b75f404421454e8f.

The next delivery addresses A1-16/17; see plan_next_parts/DIAGNOSTICS.md for its
behavior and required qualification. A1-04, A1-18 and remaining A1-13 observation/
recovery acceptance still require separate implementation, review and evidence.
A1-19 was already covered by PR45 and remains a required regression. Issue 2 is
not closed by these partial deliveries. Real landing/sync acceptance and audit13
remain separate from source qualification; the pilot stays paused.
