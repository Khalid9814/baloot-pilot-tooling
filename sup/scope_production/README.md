# Source contract only — not an enabled scope stage

This package currently provides source-shape validation, explicit reference
capture, selected-source/Owner context, and content-addressed storage primitives.
It does not install an effective scope, invoke a model, dispatch a remedy, or
validate an isolation proof. `verify_payload` validates source predicates only;
its return value is not an approved measurement or permission to run a packet.
Consumer rejection of `scope_measurement` remains unchanged.

Task documents use the recorded `input-source-context` tasks path, exact pins,
and Provider.file/task_document. Git citations bind regular blob bytes at the
measured commit. Required plan comment/blob references cannot be omitted; their
bodies are context, while proposal descriptors retain source/hash only. Current
PLAN-SCOPE authority is verified separately through the existing chained Owner
reader; measurements cannot remove original exact paths or replace that authority.

`storage.py` contains the four existing storage functions extracted verbatim
from the future transaction producer. They are internal primitives: callers must
use the checked state directory and validated paths. This stage adds no live
writer entry point, installer, background process, or command-line activation.

The later proof stage must add the full validate_record → proof_policy →
proofs.consume → isolation verify_reply chain before accepting measurements.
When the Owner-only function is separated from measurement readiness in
plan_scope.py, context.owner_constraint must switch explicitly from the present
Owner-only effective_expected_files to owner_expected_files in the same change.
Do not add a permissive fallback or copy the Owner verification implementation.

Future producer/proofs/phases/waiting/CLI modules must import storage primitives
from storage.py; do not duplicate the function bodies or import producer merely
for storage. Reconcile their imports before adding those modules. Scope activation,
request dispatch, budgets and lease ownership are separate later changes.
