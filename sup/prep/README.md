# Preparation domain

Entry: `../../prep.sh`. The entry lists every stage explicitly in original source
order. No directory glob, function wrapper around a stage, or conditional source
changes the original shell context. Shell modules are non-executable libraries
or explicit compatibility stages; they have no independent CLI.

`runtime.sh` sets slot/configuration; `guidance.sh`, `primary-evidence.sh`,
`repair-rounds.sh` and `author-selfcheck.sh` own evidence and repair accounting.
`premerge-runtime.sh`, `startup.sh`, `postgres.sh`, `load-admission.sh` and
`docs.sh` retain initialization at its original point. `packet-admission.sh`
and `packet-reservation.sh` own packet checks and reservation. `review.sh`,
`writer-admission.sh`, `writer-verification.sh`, `publication.sh`, `claims.sh`,
`owner-grants.sh` and `library-admission.sh` retain the corresponding function
families. `owner_grant` itself stays in the entry at its original sequence point
because the production Telegram bridge extracts its PYGRANT payload directly
from `prep.sh`; this compatibility boundary can move in S3 with that consumer.
`incidents.sh`, `mirror-escalation.sh`, `repair-exit.sh` and
`wake-supervisor.sh` retain incident functions at their original definition
points. Small files reflect effect/order boundaries, not arbitrary line slices.

Stages execute, in order: `workload-admission.sh`, `select-work.sh`, `clone.sh`,
`setup.sh` (function definitions), `initial-publication.sh` (definitions),
`recover-publication.sh`, `repair-existing.sh`, `adopt-existing.sh`,
`select-task.sh`, `implement-task.sh`, `publish-task.sh`. Definitions and stages
are interleaved exactly as listed by the entry and `extraction.json`.
`repair-existing.sh` stays one complete 462-line branch, the measured exception
to the 400-line target; every file is below the 600-line cap.

All modules share the original shell's globals, exports, traps, descriptors,
working directory and transaction lifetimes. `D` and state/network identities
retain their original values. Sources of shell code use `PREP_SOURCE_ROOT`,
which always points to the private verified snapshot during a real run.
`primary-evidence` function source expressions retain a D fallback solely for
existing extracted-function fixtures; production sets the pinned root first.

Before loading any shell helper, the entry checks a sealed closure manifest and
loads the snapshot bootstrap from verified bytes in memory. `snapshot.py` reads
all explicit members (including nine existing shell dependencies), rejects
missing/unreadable/nonregular/mismatched members, validates all Bash syntax,
and captures entry+closure bytes before creating a private directory. It then
re-executes the copied entry; `snapshot.sh` exports the pinned source root.
The worker materializer's four existing code-prefix relocations are normalized
for hashing only; executed bytes keep their generation-local code paths. The
origin is a literal in the captured entry, never an environment override.
Re-entry verifies the closure again; a caller's
`BALOOT_SNAPSHOT` cannot skip validation. Snapshot files/directories use 0400/0500.
The source tree can move to another generation without changing child sources.
The entry holds a read-only shared flock on its directory inode before bootstrap
reads; children inherit it. `snapshot.py` retires directories older than 1440
minutes directly under the snapshot root, only for the current uid, excluding
symlinks and trees containing symlinks or foreign entries. An exclusive
nonblocking flock on that directory excludes leased workers. The lock inode
survives partial removal failures so subsequent sweeps can retry. Same-uid `/proc` scans
of cmdline, exported environment (including `BALOOT_SNAPSHOT` and
`PREP_SOURCE_ROOT`), cwd and open descriptors also protect pre-lease workers
and children that close inherited fds while retaining a readable reference.
Each process field is independent: unreadable status skips that process;
unreadable cmdline, environment, cwd or fd inventory skips only that field.
Readable references still retain their specific snapshot. An unrelated unreadable
same-uid process cannot defeat the kernel lease: a shared lock still makes the
exclusive attempt fail even when all of that holder's procfs fields are hidden.
Failed candidate opens, locks, tree validation or removal keep that candidate and
the sweep continues with others. The process inventory is supplemental; it does
not prove the absence of an unleased, completely invisible holder. A child that
closes the descriptor must leave a readable exported reference. If it also hides
all references, its snapshot must keep a lease; deleting it cannot be justified
by this inventory. Do not use absence of a procfs reference as evidence that such
a child is dead.
Eligible directory permissions are restored with no-follow opens/fchmod before
stdlib `shutil.rmtree`; cleanup failures never abort preparation.

`resource_lifetime.sweep` handles gate/npm/Postgres resources, not snapshots.
Delivery 2 extends this same bootstrap to the explicit baloot closure and
consolidates legacy regular-file cleanup here. Legacy files require a complete
procfs inventory and exclusive file lock; any unknown liveness retains them.
Directory retirement keeps its existing independent lease contract. The new
snapguard template calls the common retirement helper and inherits a file lease.
No mutable live shell-code source remains in the production module closure.
The existing optional notification configuration is data supplied by the caller,
not a code module; its existing opt-in behavior is unchanged.

Nine legacy dependencies are copied byte-for-byte first; only five of those
copies receive explicit shell-source path relocations. Their tracked originals
are untouched. BASH_SOURCE-relative Python helper lookups in the private
resource/premerge copies retain the original D code root, whose landed/worker
generation is already pinned; moving the shell copy must not move its Python API. `closure.json` fixes those original hashes and substitutions.
`wiring.diff` audits new bootstrap code, entry wiring and every relocated line.
The landed-path and generation fences run first, in their original order and
with their original bytes, followed by preview and then closure access.
Entry tests execute each fence with preview enabled and assert its exit/arguments.

`extraction.json` maps exact parent byte ranges to modules. Reverse only the
listed source-path relocations to reconstruct the parent in memory. The proof
checks its SHA-256 and Git blob ID, and also the local parent object where a Git
checkout exists. Bash `declare -f` compares every original definition against
the moved definitions after those same audited path relocations are reversed.
This certificate is mechanical evidence, not absolute semantic equivalence.

Tests: `test_split_prep_proof.py`, `test_split_prep_size.py`, plus all existing
preparation regression IDs. `support/prep_source.py` reexports
`checks/prep_source.py`, also used by selftest and the extraction verifier. It
checks every closure hash and expands every explicit prep shell module at its
actual call site, rejecting unreferenced modules;
source-text tests keep their original assertions. It never reads the parent
blob or supplies dummy function bodies.

Repair round 1 explicitly supersedes the bootstrap wiring audit to restore
snapshot retirement and add inherited leases. The parent blob, extracted
function bytes and parent byte ranges remain unchanged; only the entry's
retained-function destination offsets move with the added bootstrap lines.
Repair round 4 supersedes that bootstrap audit for independent procfs reads and
restores the original fence-before-preview ordering. Original mapped function
bytes, parent identity and parent byte ranges remain unchanged.

For a future behavior edit, update the affected module, closure digest and entry
manifest pin. Re-extract against the immediately preceding base for another
structural split. Do not silently reseal an extraction certificate after a
behavior edit; preserve this historical certificate or supersede it explicitly.
Reserved ci-0b integration and scratch qualification details are recorded in the
S1 output `final.md`. Full merged qualification remains required before landing.

Delivery 2 explicitly supersedes the bootstrap wiring audit for shared baloot
pinning and conservative legacy-file retirement. The historical extracted prep
function bodies and parent reconstruction stay unchanged. The new closure hash,
entry pin and `wiring.diff` identify the current bootstrap; historical evidence
does not qualify this changed head.

## F15/F16/F18/F19 behavior revision

This revision explicitly supersedes structural equivalence for the modules in
`extraction.json.behavior_revisions`. The original S1 certificate is retained in
`history/s1-extraction.json`; each changed module retains its exact pre-repair
bytes with independent before/after digests. Reconstruction and the 86-function
comparison now describe those historical bytes (`declare_f=HISTORICAL_PASS`),
not the repaired behavior. `wiring.diff` shows the full current module delta.
Current closure hashes, entry pin, Bash syntax and behavioral tests apply to the
repaired code. No original qualification or parent identity was fabricated.

Claim refresh validates and journals the complete previous batch under the local
claim mutex before any replacement. A failure rolls back the batch; interrupted
or failed rollback retains the journal and primary evidence refuses consumption
until the next refresh recovers it. An I/O failure that also prevents rollback
requires recovery; it never produces a success acknowledgement. Central helper
paths derive from the central state root, not the worker's immutable code root.
Unsealed repair notes are two-way diagnostics: claim refresh retains worker-only
notes and combines differing local/central bytes without repeating an already
included version. The same rollback journal protects that reconciliation.

Repair diagnostics use `repair-notes-<pr>.md`. They are unsealed context for the
writer and supervisor, never a replacement for producer-bound primary evidence.
Escalation mirroring sends notes and the escalation, while the existing paired
publisher/state sync owns primary evidence. Roadmap choice freezes its action
report under the lock and persists the slot claim before unlocking; potentially
long remedy work runs with descriptor 7 closed (including the no-task path).
