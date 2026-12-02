# Issue14 / A4-07 R1: inactive raw artifacts

This prerequisite adds a producer, independent content verifier and pure typed
layout in `sup/worker_execution/`. It does not select, launch, activate or install
a worker service. Existing v2 production, verification, selectors, constants,
source identity, extraction certificates, vendor bytes and size exceptions are
unchanged. A4-07 remains incomplete until the separately reviewed runner and
transport/default cutover are implemented and qualified.

## Source binding and authority boundary

`ExpectedSource` is explicit input from the supervisor's code-owned verified
source or authenticated control channel, never a value reconstructed from an
incoming artifact. It contains the independently expected source commit, v2
source generation, trusted task base, landed generation and original receipt
SHA256. The producer does not discover authority through environment variables,
candidate HEAD, a `qualified` boolean, local role labels or readonly modes.
Python object construction is not an authorization boundary; a caller inventing
these facts has not acquired permission to run or publish anything.

`produce_from_landed(deployment, destination, expected)` first reads the exact
independently bound receipt as a nonregular-refusing descriptor, calls the real
`landing.verify_active`, captures its raw code members, recomputes the existing
source identity and checks the qualified generation's own identity record.
It rechecks the full landing and original receipt before writing. Comparing the
receipt's previous commit to the independently supplied task base checks a
binding; it does not derive a trusted base from that receipt. No gate results or
evidence are fabricated. Original receipt bytes are preserved verbatim.

Both real bootstrap and `run-landed`'s qualified pinned namespace are supported.
In the latter the caller passes its explicitly trusted deployment custody path,
normally the original deployment bound at `AP3_DEPLOYMENT`; the value is not
discovered or trusted automatically from that environment variable. Its original
`current` symlink/store remains visible there. Companion aliases instead traverse
the fixed `current` mount, so `alias.resolve()` and the custody generation path
have different names even when they refer to exactly the same mounted object.
The unchanged legacy lexical alias branch would reject that genuine case.
The new source-binding helper keeps full real `verify_active` verification with
that comparison disabled internally, then obligatorily checks every original
declared alias is a symlink to the actual expected object using `samefile`.
Receipt bytes and current pointer are fixed before/after the complete operation.
This is one complete contract, with no public alias-check Boolean or bypass.
Same text, matching bytes, a directory-name prefix, a nonlink clone or an alias
to a foreign inode cannot satisfy it. Passing a lexical `current` code alias as
the deployment custody root still refuses; no alternate root is inferred.

`verify_raw(destination, expected)` independently verifies the original receipt
hash/context, complete source/view inventory, bytes, types, source and view modes,
source identity and separate execution digest. Qualified raw files must match the
original regular-only landed manifest. Returned dictionaries are content facts,
not a Supervisor Task, Owner grant, current-source freshness check, runtime
capability or authorization. Any R2/R3 consumer must separately establish actual
code-owned input/channel, source freshness and runtime custody before use.

## R3 control and launch contract

At landing, authenticated sync sends the selected head, independently selected
qualification base, both generation IDs, and original receipt SHA-256 as control
metadata separate from the raw artifact. The installer verifies the artifact,
derives its raw path from the receipt digest under a fixed physical store, and
publishes a protected record bound to the exact v2 selector before flipping
the pointer. The launcher reads that selection once and pins absolute entry
and helper paths to the verified raw generation. A worker-writable selector
is NEVER source authority.

Legacy-only installs use the manifest-v2 path. Stale or invalid raw selections
refuse, and failed raw verification never silently falls back to v2.
Executable symlink compatibility remains v2-only; raw symlink execution needs
its own qualification contract. Syncing/installing a new generation on the
live pilot is a later operation requiring owner approval and is outside this PR.

## Raw layout, store and compatibility

Raw source bytes are copied without text substitutions. Source modes and derived
readonly view modes are separate fields. An execution digest binds the tagged
layout and original proof; it never replaces the v2 source-generation meaning.
Destinations are explicit, exclusive and atomically renamed without replacement
using the existing reviewed no-replace helper. No current selector or runtime
alias is published. Metadata and files refuse symlinks/nonregular inputs before
reading, and path ancestors must be physical.
Descriptor stability compares device, inode, mode, size and nanosecond mtime/ctime;
ordinary kernel atime refresh during a successful read is not source mutation.

The pure `raw_layout` resolves symlink payloads by their declared type against
the logical inventory, preserving payload bytes. Relative and canonical internal
file/directory links may resolve through other internal links; cycles, unknown
targets, escaping paths, runtime targets and traversal through files refuse.
Absolute targets are never followed into mutable host code during verification.
This is an inactive layout contract, not a source/provenance migration: the
current real landed producer rejects symlinks, and the raw qualified-artifact
verifier retains that regular-only source proof. New executable typed-link source
would require a separately reviewed qualification contract. Sealed companion
source and its current restrictions remain intact.

The existing `.ap3-generations`/`.ap3-current.json` v2 routes remain unchanged,
including their text transformations and retained manifests. Legacy-only
installations use manifest-v2; a raw artifact is never reinterpreted as v2.
Subsequent raw runner or default cutover work must preserve those old verifier
semantics and original proof history while explicitly recording new bootstrap
behavior.

## Files, consumers and dependencies

| New file | Contract | Existing production consumers changed |
| --- | --- | --- |
| `worker_execution/binding.py` | explicit expectation; real landed producer and stable original receipt | none |
| `worker_execution/model.py` | raw logical inventory, typed link graph and unchanged v2 source formula | none |
| `worker_execution/store.py` | exclusive unselected artifact writer and independent content verifier | none |
| `worker_execution/__init__.py` | narrow producer/verifier exports, no CLI/main entry | none |
| `tests/test_raw_worker_execution.py` | actual producer/real landing verifier/private malformed-source fixtures | none |

R1 adds no existing default/source/control/snapshot/isolation wiring or shared
proof sidecar. It does not overlap PR74 Scope files, PR76 supervisor Task files or
PR78 notification files; it does not broaden their authority or mode contracts.
Their actual final code and the claim/IO/source-protocol prerequisites must be
integrated before reviewing R2/R3 behavioral interaction. New package files must
be copied into any future private fixture that actually consumes them.

The hosted tests use only private synthetic landed receipts and inert source
bytes; those fixtures are validator inputs, never real qualification evidence.
Coverage includes the real producer-to-verifier path; byte/link preservation;
independent expected identity/context; ambient environment spoofing; invalid
real landing gates; source, receipt and view tampering; type/mode changes;
duplicate metadata; nonregular receipt refusal before reading; link graph
boundaries; exclusive destination; and byte-identical retained v2 artifacts.
An actual regular-file read after aging atime remains valid, while an injected
writer changing bytes during that real descriptor read refuses and retains the
new writer bytes.
The pinned-alias regression uses the existing real bootstrap exchange and actual
`run-landed.py` namespace, importing this producer from the selected immutable
code itself. It demonstrates the old lexical refusal and compares bootstrap/raw
outputs, then refuses byte-identical foreign-inode and nonlink aliases. These
hosted tests execute inert private fixture bodies, not installed services or a
live application; unavailable namespace prerequisites fail rather than skip.

Local validation is static only. The existing GitHub-hosted full suite and
connected E2E must qualify the final head, with its identity and artifacts, and
official Codex review must have no open findings before merge. Prior merged
heads and test fixture pass labels are not qualification for this head. This
unit does not reinterpret A6-08's separate paired-host ownership/release contract
or claim operational retirement on any host.
