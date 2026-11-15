# Source measurement, bounded retries and supervised activation

Typed `SCOPE_MEASUREMENT` requests enter the same reserved remedy and explicit
`plan-scope.py --measure-slice` adapter. The consumer accepts scope metadata only
through canonical ancestry, current Owner and the full four-proof verifier.
Neither a child return code nor serialized metadata supplies approval.

Each phase stores its exact envelope before invoking an effect. Unknown/crashed
attempts first reconcile an exact complete proof, before consulting backoff or
budget. Reserved interruptions become unknown; missing prerequisites before the
launch effect are recorded as not-started. Both have bounded infrastructure
retry, at most three attempts per tooling generation with the existing remedy
backoff. New generations preserve old ledger rows. A confirmed semantic FAIL
remains reusable refusal across generations, never retried until PASS.

Reconciliation-only can recover completed proofs but cannot start a new phase.
A code-owned lease/capacity refusal in the final pre-invoke guard records an
immutable no-invocation observation and removes only the reservation made by that
same call. Earlier unknown attempts are never removed or reset. A crash before
the updated ledger is saved remains conservatively reserved/unknown. Exceptions
from inside invoke or later proof capture remain counted unknown outcomes.
Waiting on governor capacity or phase backoff does not erase prior attempts. An outer
wait is bound to the exact source identity, child nonce and a finite deadline.
Its phase budget remains separate from the three-attempt transport budget.

Production Models requires current authoritative-host admission, an actual
remedy reservation and fresh governor capacity. It rechecks capacity and the
lease after canonical source reads, immediately before the launch seam. Product
`origin/main` must equal the requested full commit at effect preparation,
execution/recovery, and guarded active publication. This product commit is not
`TRUSTED_PR_BASE`, which belongs to tooling qualification. No candidate-HEAD or
historical fallback is introduced. Historical sealed proof/Replay consumption
uses only its recorded inputs and never reads live main.

The parent remedy reservation and phase mutex are retained by the owned guardian
until its process tree is reaped. Descriptor identity alone is insufficient:
lease() reasserts the exclusive flock under the claim mutex without unlocking
an inherited open description on exit. No isolation profile, network permission,
mount, new task capability, or fallback model executable is provided.

A proof catalog contains four fully verified exact phase proofs. Missing or
ambiguous subjects refuse without live fallback. Hosted fixtures inject Python
transport effects and synthetic sealed evidence into the real verifier. They do
not establish physical sandbox or paid-model qualification; all execution of
these tests is confined to hosted CI.

Renewal reconstructs the code-owned pre-scope, pre-split source row after current
root/MINI/Owner approval. It validates the old complete proof and binds the exact
prior wrapper hash. An existing pure partition needs new supervisor receipts
covering every affected nested partition before the new measurement can become
authority. The old active wrapper and old receipts remain intact while the new
full proof is retained as `pending-partition`.

The child emits exit 76 plus a bound `SCOPE_PARTITION_WAIT` receipt for that state.
The parent revalidates the pending full proof, current source and partition
closure at bounded intervals. This wait starts no child or model, spends no new
attempt, and never counts as installation or completion. The supported command
`plan-scope.py --reconcile-partitions INPUT.json` consumes an object containing
only `pending` and `supervisor_receipts` artifact references. Those references
are selectors, not grants: the existing partition verifier checks real receipt
authorship, exact old/new metadata, union, nesting, current source and Owner.
It atomically replaces the one active wrapper only after the full verifier and
freshness guard complete. Old receipts are preserved; no manual state editing
or invented assent is required. After activation the chooser refreshes inputs
and sends the current exact scope through the existing debate and packet checks.

Owner/root/completion snapshots and primary bytes are checked after lengthy
verification and before active publication, followed by postpublication checks.
Independent external source documents do not form a filesystem transaction with
the active wrapper; this is a freshness check, not an impossible cross-system
atomicity guarantee. The wrapper's lock and exact digest protect its own CAS.

Retry generation hashes production Python/Shell source in the actual code root,
sup and its Python packages, excluding tests/cache/state. It is content identity,
not a qualification receipt. Existing landed and exact-head hosted CI gates
remain required. Confirmed semantic FAIL cannot be reset by a changed generation.
