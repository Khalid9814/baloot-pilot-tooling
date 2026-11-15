# Source-bound scope measurement, proofs and guarded dispatch

This package currently provides source-shape validation, explicit reference
capture, selected-source/Owner context, and content-addressed storage primitives.
It now also consumes complete scope proofs through the full isolation verifier.
The chooser can emit typed SCOPE_MEASUREMENT only from current verified open
source scope. Remedy dispatch and the explicit plan-scope CLI enter the same
reservation, authoritative-host, fresh-capacity and current-source guards.
Preparing or reviewing this code does not run a measurement or activate a host.
`verify_payload` validates source predicates only; only `validate_record` checks
all four exact proofs and independent reviews. Neither verification API activates
a packet or installs a scope by itself. Canonical consumers now admit
`scope_measurement` only after full current root/MINI ancestry, scope proof and
current Owner verification. Caller metadata and reviewed mini bundles cannot
assert derived scope authority.

Task documents use the recorded `input-source-context` tasks path, exact pins,
and a descriptor-checked live reader or saved-only Replay reader before
task_document verification. Git citations bind regular blob bytes at the
measured commit. Required plan comment/blob references cannot be omitted; their
bodies are context, while proposal descriptors retain source/hash only. Current
PLAN-SCOPE authority is verified separately through the existing chained Owner
reader; measurements cannot remove original exact paths or replace that authority.

`storage.py` contains shared internal storage primitives. Content-addressed
scope reads pin directory/file handles, reject nonregular files and enforce
their existing byte limits before allocation. Callers must use checked state
directories and validated paths. Installation is reachable only through the
verified guarded transaction; no background service or automatic deployment is added.

The proof stage supplies validate_record → proof_policy → proofs.consume →
isolation verify_reply. It requires the separately qualified scoped-analysis
boundary. Missing boundary support is a dependency error, never a fallback.
The consumer/lineage integration reconstructs identities before applying scopes
and preserves approved amendments and pure subdivisions. Discovery, measurement and both reviews require four distinct
launcher-proven session instances and run IDs; content-addressed metadata alone
does not establish isolation or current authority.
The negative-review predicate verifies an actual negative verdict and its exact
discovery/measurement/review proofs. It grants no scope approval or transport
status; later orchestration must also establish current authority and its
confirmed phase ledger before treating a refusal as permanent.
context.owner_constraint calls owner_expected_files explicitly. The public
readiness guard checks pending or stale measurement separately, after current
Owner refusal has been evaluated. Full authority comes from canonical reconstruction,
not from the metadata shape checks in that readiness helper.

Producer/proofs/phases import shared storage primitives from storage.py. Future
waiting/CLI modules must do the same. Models and phase attempts now carry the
phase/remedy leases into the owned guardian, which retains them until reaping;
the descriptors are not passed to the sandbox payload. Current host, reservation,
PLAN-SCOPE and fresh-governor checks remain required before live phase preparation.
Only the registered typed request enters scope dispatch; UNKNOWN, PLAN_FIX,
MATERIALIZE and REMEASURE remain supervisor-directed and cannot start these models.
See TRANSACTIONS.md for the bounded retry and reconciliation contract.

Current canonical root/MINI approval and primary sources are rechecked before
effects and proof recovery/consumption, under the installation lock, and across
full cached/final verification. A valid older measurement can be renewed only
after full verification and binding the exact prior wrapper digest; malformed
or changed records never become replacement authority. Scope handling preserves
existing packet bytes and returns to the chooser; it cannot fall through to packet writing.

The phase module now defines SemanticRefusal and checks exact confirmed refusal
ledger identity/budgets. The producer raises that type only for a confirmed
negative review with its retained full proof; malformed outputs remain ordinary
errors and do not authorize resampling. These helpers grant no transport status:
the current-authority receipt consumer verifies the exact proof and ledger before
a child exit code can establish a permanent refusal.

CLI/child-transport/configuration/wait/refusal helpers now have explicit source
path forwarding through the typed chooser/remedy/CLI flow. Proof-catalog mode
accepts only complete verified fixtures/receipts and has no live fallback.
A child exit code alone grants no permanent semantic status: the receipt must bind
current input, slice, nonce and time, and its negative review/full proofs/exact
confirmed phase ledger are revalidated under current authority. Local errors stay
bounded transport failures; reconcile-only may recover a proven refusal without
new models or a new outer attempt. Waiting retains the separate phase budget.
Hosted tests cover the actual chooser → remedy reservation → CLI/full-proof
catalog → current install → generator refresh → packet consumer journey, including
missing/partial packets and stale base/source/Owner refusals. Original measurement
and input integration assertions remain alongside the existing single-entry E2E
scenario. These synthetic tests require real hosted execution; local source checks
do not establish qualification or authorize deployment/live operation.

Scope Git capture now bounds inventory to 8 MiB, each regular source blob to
256 KiB, and retained inspected source bytes to 2 MiB before body capture. Blob
OID/type/size preflight precedes the body; partial output never becomes a saved
success. Sealed historical Replay reads only its saved Git results. The trusted
pilot_git preflight also drains index/HEAD as a constant-memory gitlink predicate
without imposing a general repository inventory-size limit. Its fixed metadata
reads refuse config/registry data above 1 MiB, short path/ref data above 64 KiB,
and retained diagnostics above 64 KiB; these explicit fail-closed limits also
apply to other pilot_git callers. Deadlines retain the existing process group
and reap owned children. This bounds captured data, not all native Git working
memory, and removes no config, nested-worktree, gitlink or registered guard.
