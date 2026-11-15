# Source, proofs and transactions — not an enabled scope stage

This package currently provides source-shape validation, explicit reference
capture, selected-source/Owner context, and content-addressed storage primitives.
It now also consumes complete scope proofs through the full isolation verifier.
Internal transaction/admission helpers are now available, including a producer
that installs only a fully verified record. No CLI, chooser request or remedy
dispatch is connected to them. This stage does not start an effect by itself.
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
directories and validated paths. This stage adds no live
writer entry point, background process, or command-line activation.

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
Scope activation and typed request/remedy wiring remain separate later changes.
See TRANSACTIONS.md for the bounded retry and reconciliation contract.

Current canonical root/MINI approval and primary sources are rechecked before
effects and proof recovery/consumption, under the installation lock, and across
full cached/final verification. A valid older measurement can be renewed only
after full verification and binding the exact prior wrapper digest; malformed
or changed records never become replacement authority. CLI/remedy/typed request
wiring remains a separate, inactive Stage5 dependency.

The phase module now defines SemanticRefusal and checks exact confirmed refusal
ledger identity/budgets. The producer raises that type only for a confirmed
negative review with its retained full proof; malformed outputs remain ordinary
errors and do not authorize resampling. These helpers grant no transport status:
the later current-authority receipt consumer must be delivered before a child
exit code can establish a permanent refusal.
