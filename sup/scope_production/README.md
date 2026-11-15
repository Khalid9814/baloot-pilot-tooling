# Source, proofs and transactions — not an enabled scope stage

This package currently provides source-shape validation, explicit reference
capture, selected-source/Owner context, and content-addressed storage primitives.
It now also consumes complete scope proofs through the full isolation verifier.
Internal transaction/admission helpers are now available, including a producer
that installs only a fully verified record. No CLI, chooser request or remedy
dispatch is connected to them. This stage does not start an effect by itself.
`verify_payload` validates source predicates only; only `validate_record` checks
all four exact proofs and independent reviews. Neither verification API activates
a packet or installs a scope by itself. Consumer rejection of `scope_measurement`
is unchanged.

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

Producer/proofs/phases import shared storage primitives from storage.py. Future
waiting/CLI modules must do the same. Models and phase attempts now carry the
phase/remedy leases into the owned guardian, which retains them until reaping;
the descriptors are not passed to the sandbox payload. Current host, reservation,
PLAN-SCOPE and fresh-governor checks remain required before live phase preparation.
Scope activation and typed request/remedy wiring remain separate later changes.
See TRANSACTIONS.md for the bounded retry and reconciliation contract.

Activation is blocked until current canonical root/MINI approval is rechecked
before every phase and installation; PLAN-SCOPE alone does not establish that
authority. The internal producer still receives its initial row from its caller.
See TRANSACTIONS.md for the required final task-context guard.

The phase module now defines SemanticRefusal and checks exact confirmed refusal
ledger identity/budgets. These internal helpers grant no transport status; the
later proof-backed producer classification and current-authority receipt consumer
must be delivered before a child exit code can establish a permanent refusal.
