# Measured pure-partition renewal

A measured parent with unfinished pure children cannot replace its effective
measurement independently of those children's supervisor receipts. The children
bind the parent's complete measurement metadata. Rewriting their old receipt
would invent approval; installing only the new parent breaks the effective plan.

`producer.produce` therefore returns `status="pending-partition"` and a `pending`
artifact reference when replacement needs reconciliation. It retains the fully
proved new measurement, the exact old wrapper bytes/digest, and every affected
nested partition. The old effective wrapper and all partition files remain
unchanged. Pending proof is not installed authority or task completion. Existing
old children fail current-base qualification; the pending status does not
authorize their execution or packet preparation.

The supported supervisor API is:

```python
from scope_production.partitions import reconcile
result = reconcile(plan, canonical_source, provider, pending_reference,
                   new_supervisor_receipt_references)
```

Each supplied reference is a real, independently retained PURE_SPLIT supervisor
receipt with both Claude/Codex assents. It preserves the retained parent and child
identities, supplies complete newly measured child rows, and includes
`replaces_partition_sha256`: SHA256 of the canonical JSON encoding of the exact
previous partition proposal. Its children bind the new parent's measurement
metadata. Every affected nested partition must have a corresponding new receipt.
The API never writes, edits or invents a supervisor receipt.

Reconciliation revalidates the pending artifact, full old/new proofs, current
root/MINI/Owner and source context, exact old wrapper, and the complete retained
partition set. Inside the same scope installation lock, it reconstructs the
entire proposed effective plan in a local read view. This proves actual nested
partition identity, ordering, all non-varying parent fields, file union, current
Owner, receipt hashes and independent assent before publication. A final current
source/old-wrapper check and current primary-byte verification follow the last full
proof validator. The enclosing Owner/source stability guard must exit successfully
before the atomic replacement; a late validation-time revocation leaves the old
wrapper and pending proof intact.

A single atomic replacement of the active scope wrapper publishes both the new
measurement and its validated partition replacements. Old partition files remain
immutable evidence. Provider and Replay select replacements from the active
wrapper's exact-digest history; selection itself grants no authority. Full scope
history and every new receipt are checked, and the unchanged actual pure-split
verifier still checks the canonical parent and all original boundaries. A final
post-publication current-source/full-proof check precedes `status="installed"`.
Retry with the same receipts, in any order, is idempotent and revalidates current
authority. Changing an old file, receipt, proof, source or approval fails closed.

Each pending/active retained wrapper uses the existing 2-MiB artifact byte cap.
History reconstruction is bounded to 32 reconciliation generations; exhaustion
fails closed and does not discard history or manufacture an independent new
partition. This cap is explicit and requires a separately reviewed provenance
migration if ever exhausted. Scope phase attempts, refusal/cache semantics and
original isolation bounds are unchanged.

This module is an internal supervisor API, not a new background service, CLI
activation or model invocation. Later caller integration must treat pending as
waiting for supervisor reconciliation, never as successful installation.
