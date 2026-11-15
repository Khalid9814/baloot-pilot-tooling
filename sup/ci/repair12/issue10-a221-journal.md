# A2-21: explicit supervisor JOURNAL context

`SUPERVISOR.md:4–7` declares the human supervisor's append-only dated journal at
`baloot-state/JOURNAL.md`; `docs/ops/AUTOPILOT_JOURNAL.md` is its batch/incident
mirror. The exporter reads that declared source only, not either Owner ledger
or the mirror. It does not write or populate production history.

Prep captures a source snapshot after clone, before chooser/repair handoff.
The new stdlib helper `sup/prep/journal.py` is included in the explicit prep
closure and invoked from its pinned PREP_SOURCE_ROOT. The clone receives a
capture id plus independently held manifest digest in its shell variable;
subsequent rendering must match that exact token, full artifact, canonical
view and repository view. A replaceable manifest cannot supply its own expected
digest. These are diagnostic bindings, not scope/Owner permissions.

The code-owned S may be an existing v2 runtime alias; the exporter resolves that
root once, opens its physical directory chain without following raced links,
and opens JOURNAL with NOFOLLOW|NONBLOCK. The leaf must be regular before any
read. Device/inode/mode/uid/size/nanosecond mtime/ctime and root/path custody are
rechecked across capture. Ordinary atime refresh is ignored.

The observed source size must be at most 16 MiB before reading. Exactly that
finite byte count is copied in chunks under a three-second process-local read
timer; EOF-short, growth, replacement or mutation refuses a usable snapshot.
It never chases an append. Size refusal has no invented truncated full file.
Timeout/change preserves captured bytes as `JOURNAL.partial`, with its actual
hash/length and `full=false`. Stable valid/empty sources retain `JOURNAL.raw`
unchanged, including Markdown links, CRLF and Unicode. Invalid UTF-8 retains
the complete raw bytes but renders unavailable, never silently drops bytes.

Missing, empty and unavailable have explicit distinct nonempty context. Unknown
line/match counts are null, not fabricated zero. These semantic absences remain
advisory and do not consume a fix round or prevent approved work. Failure to
create/verify the promised handoff uses existing infrastructure `bail` before
chooser/writer, preserving suspect artifacts rather than overwriting them.

The complete artifact, manifest and canonical view live at
`W/supervisor-journal/<id>/`; only the bounded rendered view is in repository
`.autopilot/supervisor-journal.md`. Existing prep isolation already exposes W
read-only and repo writable, so the writer can read full evidence without a new
mount or exposing full supervisor state. Raw link text stays outside source
validators. The view alone flattens Markdown links, explicitly as rendering.

The view is at most 8192 UTF-8 bytes and 30 selected records. Existing PRs
prioritize the latest 20 exact PR references and latest 10 global records;
new tasks use the latest 30 records without inventing a PR. Selection preserves
source order, identifies line references/counts/omissions and marks clipped
excerpts with a full-raw pointer. `#7` does not match `#70`. No status claims
complete history, continuing freshness or that an incident was resolved.

Captured SHA256 binds observed bytes. The declared human producer supplies no
cryptographic prior history seal; this does not prove that unseen source history
was never edited before first capture. It detects source capture races and later
artifact/view tampering, not an invented authenticity chain or ledger substitute.

The actual select-task consumer verifies before its GitHub-state pipeline,
avoiding error loss inside a shell pipeline. Repair verifies before constructing
the writer prompt and includes the identified context and absence instruction.
Primary evidence, Scope, Owner grants, accounting and repair-round semantics
remain unchanged. Repeated captures cannot replace an existing repository view;
interrupted/unknown artifacts remain for diagnosis and cannot become usable.

## Explicit behavior proof

This changes bootstrap context behavior; it is not structural equivalence.
Original extraction.json, wiring.diff, parent blob/ranges, s1-extraction history
and all existing history bytes remain immutable. Clone's exact prior bytes are
retained as new history/clone.sh.before. The existing behavior-revisions sidecar
adapts clone/select-task/repair-existing, preserving earlier F15/F16/F18/F19
guards and existing historical hashes. Only current closure, prep entry literal
and digest, current behavior wiring/digests and adapted reasons change. No
original reseal or waiver renewal occurs.

The new hosted tests exercise actual CLI capture/render; current/missing/empty;
runtime-root aliases; FIFO/directory/leaf symlink/permission/encoding refusal;
bounded exact-PR Unicode rendering with full raw retention; observed size/time
limits; source mutation; raw/view/consistent-manifest tamper; repeated capture;
and actual clone/select-task modules plus the actual repair prompt fragment.
External clone/Git/chooser/resource effects are inert private adapters, not model
or API calls; production context export/render code remains real.

Local checks are static only. Hosted full-suite/selftest/connected E2E and clean
official Codex review must qualify the final immutable head before merge. This
unit addresses A2-21 source acceptance only, not other Issue10 findings or live
deployment/journal population on either host. Pending claim/raw-R2 prep seal
changes must rebase after actual merge; no overlapping open PR is permitted.
