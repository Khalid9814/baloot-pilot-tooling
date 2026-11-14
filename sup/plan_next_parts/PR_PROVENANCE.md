# Plan PR agreement provenance (A1-14)

An admitted plan task carries a supervisor-owned receipt with the slice,
normalized packet hash, exact packet SHA-256, measured base and verified
agreement URL/input/agreement digests. The handoff includes an informational
copy; publication consumes the authoritative state receipt, not worker JSON.

Before initial PR creation, the existing fenced `ensure-plan-token.py`
dispatches the agreement helper and appends one pilot-owned provenance block.
Existing correct blocks remain unchanged. Wrong-task, stale or ambiguous
blocks refuse publication. Authored body bytes remain intact.

Recovery fetches the exact remote open PR's number/head/branch/base/body.
It repairs only an absent block using remote authored prose, rechecks the
observed snapshot before editing, reads back, and binds the PR before custody
release. GitHub's body edit API has no atomic compare-and-swap here; a final
read/write race remains possible. The checks are not an atomic update claim.
Existing different admissions are immutable; exact retries are idempotent.
If recovery makes another author repair, the first binding stays unchanged
and a separate receipt retains the freshly reconciled head under the same
admission, branch and base. A new head cannot replace agreement authority.

Receipt publication/history append/rollback and receipt consumers share the
chooser's existing publication mutex. Failed history append restores the
previous receipt before releasing that mutex and restores the prior handoff.

This change does not require historical PRs to invent new receipts. A later
global completion-contract rollout needs a trusted migration/cutoff policy;
missing receipt alone must not become a legacy exemption.

The original oversized prep extraction certificate, wiring proof and runtime
entry inventory stay byte-identical. `prep/behavior-revisions.json` binds the
small current behavior revision to those original proofs, and
`prep/behavior-wiring.diff` records the exact change to the wiring proof.
Historical reconstruction and Bash declarations remain checked independently.

Hosted regressions cover identity/body mismatches, regenerated bodies,
existing-PR recovery, idempotency, pending receipt visibility and rollback.
Local verification is static only; exact-head GitHub Codex review and full
hosted qualification are required before merge.
