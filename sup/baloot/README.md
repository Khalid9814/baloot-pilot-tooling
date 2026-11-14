# Merge-slot shell domain

`../../baloot.sh` keeps the landed-entry fence and the `tg` function consumed
directly by watchdog. Twelve explicit modules retain the original order and
top-level shell context: runtime, repair, publication, disposition, evidence,
merge journal, review runtime, startup, active slot, idle maintenance, admission
and checkout. No new function wrapper changes globals, descriptors, `exit`,
traps or working directories. The largest module is the complete 332-line
active-slot branch. Every module is below 600 physical lines.

The entry uses the existing digest-checked `sup/prep/snapshot.py` bootstrap with
an explicit `baloot.sh` manifest identity. The bootstrap now accepts either
prep or baloot; prep remains its default. Before loading patch-id or any other
shell helper it validates every closure member and Bash syntax, copies the
closure into private 0400/0500 files/directories, and re-executes the entry.
Re-entry validates again, even with a supplied `BALOOT_SNAPSHOT`. An inherited
shared directory flock precedes bootstrap reads. `BALOOT_SOURCE_ROOT` selects
only copied shell sources. Worker code-prefix relocation is normalized for
hashing while execution retains generation-local paths, as in prep.

Legacy shell dependencies remain unchanged in the repository. `closure.json`
records their hashes and source substitutions applied only to private copies.
Source-relative Python helpers in premerge, mergegate and resource lifetime
retain the original `D` identity. Other Python helpers, state locations, model
choices and merge policies are unchanged. Source-location diagnostics may name
the extracted module rather than the former monolithic source.

`extraction.json` maps the actual module bytes back to the parent Git blob,
allowing only its listed source-path rewiring. `checks/baloot_source.py` checks
the manifest pin and all member hashes, then expands explicit modules at their
call sites. Existing source-text regression tests and the connected E2E use
this view; they retain their test IDs and assertions. There is no historical
parent or dummy-body fallback for those consumers. `tg` stays byte-identical
and visible directly in the entry for watchdog's existing sed consumer.

## Explicit lifecycle changes in delivery 2

This PR includes the approved legacy snapshot cleanup consolidation, not just
file movement. Both entries and the snapguard template use the same retirement
implementation. Old direct-child, same-owner regular files now require a
complete procfs liveness inventory, no references, an exclusive nonblocking
file lease, and matching inode/owner/mode/mtime before removal. An unreadable
process field, failed open/lock, replacement or deletion error keeps the file.
The new legacy guard inherits a shared file lease. It no longer runs an
age-only `find -delete`. Its retirement CLI uses `/tmp`, matching its creation
path; failure to run cleanup is best-effort and cannot force unsafe deletion.

Directory retirement retains the existing lease and supplemental procfs
contract. It continues independently when legacy-file liveness is unknown.
Existing unleased legacy workers with completely invisible references cannot
be declared dead; incomplete observation retains all old regular files. This
can retain files longer on restrictive procfs mounts. Symlinks and foreign
owners are never swept. No security or isolation setting is relaxed.

The bootstrap-before-helper ordering, complete immutable closure, and new
cleanup rules are explicit wiring/lifecycle changes. The byte certificate
proves the moved shell bodies, not universal semantic equivalence. Hosted
qualification must exercise closure refusal, re-entry, worker relocation,
snapshot lifetime and the existing merge/disposition/E2E contracts before merge.
