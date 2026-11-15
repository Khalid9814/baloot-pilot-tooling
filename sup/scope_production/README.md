# Source and proof verification — not an enabled scope stage

This package currently provides source-shape validation, explicit reference
capture, selected-source/Owner context, and content-addressed storage primitives.
It now also consumes complete scope proofs through the full isolation verifier.
It does not install an effective scope, invoke a model, or dispatch a remedy.
`verify_payload` validates source predicates only; only `validate_record` checks
all four exact proofs and independent reviews. Neither API activates a packet
or installs a scope. Consumer rejection of `scope_measurement` is unchanged.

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
writer entry point, installer, background process, or command-line activation.

The proof stage supplies validate_record → proof_policy → proofs.consume →
isolation verify_reply. It requires the separately qualified scoped-analysis
boundary. Missing boundary support is a dependency error, never a fallback.
The consumer/lineage integration must be reviewed separately before admitting
measurements. Discovery, measurement and both reviews require four distinct
launcher-proven session instances and run IDs; content-addressed metadata alone
does not establish isolation or current authority.
The negative-review predicate verifies an actual negative verdict and its exact
discovery/measurement/review proofs. It grants no scope approval or transport
status; later orchestration must also establish current authority and its
confirmed phase ledger before treating a refusal as permanent.
When the Owner-only function is separated from measurement readiness in
plan_scope.py, context.owner_constraint must switch explicitly from the present
Owner-only effective_expected_files to owner_expected_files in the same change.
Do not add a permissive fallback or copy the Owner verification implementation.

Future producer/proofs/phases/waiting/CLI modules must import storage primitives
from storage.py; do not duplicate the function bodies or import producer merely
for storage. Reconcile their imports before adding those modules. Scope activation,
request dispatch, budgets and lease ownership are separate later changes.
